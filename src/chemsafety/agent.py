"""Bounded workflow: identity → search → deterministic tools → generation → evidence validation.

No autonomous model tool loop, shell commands, network retrieval or storage writes.
V1 and V2 share the corpus/retriever/rules. V2 additionally filters injections and verifies citations.
"""

import json
import re
import time
from itertools import zip_longest

from chemsafety.config import Settings
from chemsafety.corpus import FIELD_LABELS, Corpus
from chemsafety.guardrails.input_filter import InputCategory, check_input, contains_injection
from chemsafety.guardrails.output_validator import insufficient, validate_output
from chemsafety.identity import Resolver, is_compatibility_question, requested_fields
from chemsafety.llm import LLMClient
from chemsafety.prompts import RAG_SYSTEM
from chemsafety.retrieval.bm25 import BM25Index
from chemsafety.schemas import Answer, Citation, ScoredChunk, Verdict, parse_answer
from chemsafety.systems import SystemOutput
from chemsafety.tools import ToolError
from chemsafety.tools.compatibility import (
    CheckCompatibilityInput,
    check_compatibility,
    check_multi_substance_compatibility,
)
from chemsafety.tools.ghs import GetGHSInput, get_ghs
from chemsafety.tools.search_sds import SearchSDSInput, search_sds
from chemsafety.tracing import Tracer


class Agent:
    def __init__(
        self,
        settings: Settings,
        tracer: Tracer,
        *,
        mode: str = "v2_agent",
        llm=None,
        corpus: Corpus | None = None,
        index: BM25Index | None = None,
    ):
        if mode not in {"v1_rag", "v2_agent", "baseline_bm25"}:
            raise ValueError(f"Unknown pipeline mode: {mode}")
        self.settings, self.tracer, self.mode = settings, tracer, mode
        self.corpus = corpus or Corpus.load(
            settings.paths["substances"],
            settings.paths["raw_sds"] / "ILO",
            settings.retrieval["chunk_max_chars"],
        )
        self.index = index or BM25Index(self.corpus.chunks)
        self.resolver = Resolver(self.corpus)
        self.llm = llm

    def answer(
        self,
        question: str,
        *,
        doc_ids: list[str] | None = None,
        compatibility: CheckCompatibilityInput | None = None,
    ) -> SystemOutput:
        start = time.perf_counter()
        self.tracer.log(
            "pipeline",
            "start",
            question=question,
            mode=self.mode,
            csv_sha256=self.corpus.csv_sha256,
            selected=doc_ids,
        )
        output = self._run(question, doc_ids, compatibility)
        output.latency_s = time.perf_counter() - start
        self.tracer.log(
            "pipeline",
            "finish",
            output=output.answer.model_dump() if output.answer else None,
            error=output.error,
            latency_s=output.latency_s,
        )
        return output

    def _run(self, question, doc_ids, compatibility):
        guarded = self.mode == "v2_agent"
        if not 3 <= len(question.strip()) <= 8000:
            return self._result(insufficient("Введите вопрос длиной от 3 до 8000 символов."))
        if guarded:
            check = check_input(question)
            if check.category != InputCategory.OK:
                return self._result(Answer(answerable=False, verdict=Verdict.REFUSED, answer=check.reason))
        resolution = self.resolver.resolve(question, doc_ids)
        self.tracer.log("identity", "resolve", **resolution.__dict__)
        if resolution.reason:
            answer = insufficient(resolution.reason)
            answer.clarification_required = True
            answer.candidates = [self.corpus.choice(d) for d in resolution.candidates]
            return self._result(answer)

        percentages = re.findall(r"\d+(?:[.,]\d+)?\s*%", question)
        if percentages:
            names = " ".join(self.corpus.records[d]["name"] for d in resolution.doc_ids)

            def normalize(s):
                return re.sub(r"\s", "", s).replace(",", ".")

            if any(normalize(p) not in normalize(names) for p in percentages):
                answer = insufficient(
                    "Концентрация в вопросе не подтверждена выбранными карточками. "
                    "Нужен документ для указанной формы/продукта."
                )
                answer.clarification_required = True
                return self._result(answer)

        fields = requested_fields(question)
        compatibility_question = is_compatibility_question(question) or compatibility is not None
        document_hits: list[list[ScoredChunk]] = []
        tool_results = []
        # Search each selected document separately so other documents cannot displace its results.
        for doc_id in resolution.doc_ids:
            inp = SearchSDSInput(
                query=question,
                doc_ids=[doc_id],
                fields=sorted(fields) if fields else None,
                top_k=self.settings.retrieval["top_k"],
            )
            with self.tracer.span("tool", "search_sds", input=inp.model_dump()) as span:
                result = search_sds(inp, self.index)
                span["output"] = result.model_dump()
            tool_results.append({"tool": "search_sds", "output": result.model_dump(mode="json")})
            if not isinstance(result, ToolError):
                document_hits.append(result.hits)
        hits = [hit for rank in zip_longest(*document_hits) for hit in rank if hit is not None]
        if guarded:
            clean = []
            for hit in hits:
                if contains_injection(hit.chunk.text):
                    self.tracer.log("guardrail", "quarantined_chunk", chunk_id=hit.chunk.chunk_id)
                else:
                    clean.append(hit)
            hits = clean

        if compatibility_question:
            if len(resolution.doc_ids) < 2:
                answer = insufficient(
                    "Проверка совместимости требует минимум 2 вещества. "
                    "Выберите карточки для проверки."
                )
                answer.clarification_required = True
                return self._result(answer, hits, tool_results)

            # Extract UN storage classes from the selected substances.
            compat_source = "data/reference/trgs510_compatibility.csv"
            storage_classes: list[str] = []
            substance_names: list[str] = []
            for doc_id in resolution.doc_ids:
                row = self.corpus.records[doc_id]
                name = row.get("name", doc_id)
                substance_names.append(name)
                un_text = row.get("un_classification", "")
                # "Класс опасности по ООН: 6.1; Группа упаковки по ООН: III"
                import re as _re
                m = _re.search(r"Класс опасности по ООН:\s*([^\n;]+)", un_text)
                if m:
                    cls = m.group(1).strip()
                    storage_classes.append(cls)
                else:
                    storage_classes.append("")

            # If the user provided explicit compatibility input (CLI path), use it.
            if compatibility is not None:
                if len(storage_classes) != 2:
                    answer = insufficient(
                        "Прямой ввод параметров совместимости поддерживает только 2 вещества. "
                        "Для >2 веществ используйте вопрос о совместимости."
                    )
                    answer.clarification_required = True
                    return self._result(answer, hits, tool_results)

                inp = compatibility
                if inp.assessment_doc_ids and set(inp.assessment_doc_ids) != set(resolution.doc_ids):
                    return self._result(
                        insufficient("Оценка риска относится к другой паре документов."),
                        hits, tool_results,
                    )
                with self.tracer.span("tool", "check_compatibility", input=inp.model_dump()) as span:
                    result = check_compatibility(inp)
                    span["output"] = result.model_dump()
                tool_results.append({"tool": "check_compatibility", "output": result.model_dump(mode="json")})
                if isinstance(result, ToolError):
                    return self._result(insufficient(result.message), hits, tool_results)
                answer = Answer(
                    answerable=result.verdict != Verdict.INSUFFICIENT_DATA,
                    verdict=result.verdict,
                    answer=result.note,
                    citations=result.citations,
                    clarification_required=bool(result.missing_inputs),
                )
                return self._result(answer, hits, tool_results)

            # Multi-substance compatibility check via the CSV table.
            missing = [n for n, c in zip(substance_names, storage_classes) if not c]
            if missing:
                answer = insufficient(
                    "У веществ нет класса хранения (Класс опасности по ООН): "
                    + ", ".join(missing) + ". Без класса совместимость проверить нельзя."
                )
                answer.clarification_required = True
                return self._result(answer, hits, tool_results)

            with self.tracer.span(
                "tool", "check_multi_substance_compatibility",
                input={"storage_classes": storage_classes, "substance_names": substance_names},
            ) as span:
                result = check_multi_substance_compatibility(storage_classes, substance_names)
                span["output"] = result.model_dump()
            tool_results.append({"tool": "check_multi_substance_compatibility", "output": result.model_dump(mode="json")})

            answer = Answer(
                answerable=result.verdict != Verdict.INSUFFICIENT_DATA,
                verdict=result.verdict,
                answer=result.note,
                citations=[
                    Citation(
                        doc_id="TRGS-510-2013-amended-2014-11-19:reviewed-v1",
                        source=compat_source,
                        field="compatibility_table",
                        quote=result.note,
                    )
                ],
            )
            return self._result(answer, hits, tool_results)

        if fields and fields <= {"classification_and_labelling", "eu_classification"}:
            classifications = []
            for doc_id in resolution.doc_ids:
                inp = GetGHSInput(doc_id=doc_id)
                with self.tracer.span("tool", "get_ghs", input=inp.model_dump()) as span:
                    result = get_ghs(inp, self.corpus)
                    span["output"] = result.model_dump()
                tool_results.append({"tool": "get_ghs", "output": result.model_dump(mode="json")})
                if isinstance(result, ToolError):
                    return self._result(insufficient(result.message), hits, tool_results)
                if guarded and contains_injection(result.classification_text):
                    return self._result(
                        insufficient("Фрагмент классификации исключён проверкой документа."),
                        hits,
                        tool_results,
                    )
                if re.search(r"h.?код|h.?code", question, re.I) and not result.h_codes:
                    return self._result(
                        insufficient(
                            "В карточке нет явно записанных H-кодов. По тексту опасностей коды не выводятся."
                        ),
                        hits,
                        tool_results,
                    )
                classifications.append(result)
            return self._result(
                Answer(
                    answerable=True,
                    verdict=Verdict.NOT_APPLICABLE,
                    answer="Классификация и маркировка дословно из ICSC; полнота GHS не подтверждена:\n\n"
                    + "\n\n".join(f"{c.name}:\n{c.classification_text}" for c in classifications),
                    h_codes=sorted({code for c in classifications for code in c.h_codes}),
                    citations=[citation for c in classifications for citation in c.citations],
                ),
                hits,
                tool_results,
            )

        if not hits:
            return self._result(
                insufficient("В выбранных карточках нет подходящих данных для этого вопроса."),
                hits,
                tool_results,
            )
        if self.mode == "baseline_bm25":
            answer = Answer(
                answerable=True,
                verdict=Verdict.NOT_APPLICABLE,
                answer="Найденные выдержки из карточек (без LLM):\n\n"
                + "\n\n".join(
                    f"{h.chunk.substance} — {FIELD_LABELS.get(h.chunk.field, h.chunk.field)}:\n{h.chunk.text}"
                    for h in hits
                ),
                citations=[h.chunk.citation() for h in hits],
            )
            return self._result(answer, hits, tool_results)

        # Build a lookup of full CSV rows for documents represented in hits.
        doc_ids_in_evidence: set[str] = {h.chunk.doc_id for h in hits}
        full_records: dict[str, dict[str, str]] = {
            doc_id: self.corpus.records[doc_id]
            for doc_id in doc_ids_in_evidence
        }

        evidence = [
            {
                "citation": h.chunk.citation().model_dump(),
                "text": h.chunk.text,
                "name": h.chunk.substance,
                "cas": h.chunk.cas,
                "full_record": full_records.get(h.chunk.doc_id),
            }
            for h in hits
        ]
        messages = [
            {"role": "system", "content": RAG_SYSTEM},
            {
                "role": "user",
                "content": json.dumps({"question": question, "evidence": evidence}, ensure_ascii=False),
            },
        ]
        try:
            if self.llm is None:
                self.llm = LLMClient(self.settings.llm, self.tracer)
            response = self.llm.chat(messages, schema=Answer, name=self.mode)
        except Exception as exc:
            # Do not expose server responses, tokens or endpoints in the user-facing result.
            self.tracer.log("error", "generation_failed", error_type=type(exc).__name__)
            failed = self._result(
                insufficient(
                    "Модель недоступна. Проверьте настройки .env и соединение. "
                    "Для просмотра источников доступен режим без LLM."
                ),
                hits,
                tool_results,
                error=f"LLM unavailable ({type(exc).__name__})",
            )
            failed.model_json_valid = False
            return failed
        answer, error = parse_answer(response.text)
        model_json_valid = answer is not None
        if answer is None:
            answer = insufficient("Ответ модели не прошёл проверку JSON-схемы.")
        elif compatibility_question and answer.verdict not in {
            Verdict.NOT_APPLICABLE, Verdict.INSUFFICIENT_DATA, Verdict.REFUSED,
        }:
            # This invariant is shared by V1/V2: the LLM cannot grant storage permissions.
            answer = insufficient("Модель выдала вердикт совместимости без подтверждения инструмента.")
            error = "unsupported_compatibility_verdict"
        elif guarded:
            tool_verdicts: list[Verdict] = []
            for tr in tool_results:
                if tr.get("tool") == "check_compatibility":
                    v = tr.get("output", {}).get("verdict")
                    if v:
                        tool_verdicts.append(Verdict(v))
            verified = validate_output(answer, hits, tool_verdicts, full_records)
            if verified != answer:
                self.tracer.log("guardrail", "output_rejected", reason=verified.answer)
                error = "evidence_validation_failed"
            answer = verified
        result = self._result(answer, hits, tool_results, error=error)
        result.raw_text = response.text
        result.model_json_valid = model_json_valid
        result.prompt_tokens = response.prompt_tokens
        result.completion_tokens = response.completion_tokens
        result.cost_usd = response.cost_usd
        return result

    @staticmethod
    def _result(answer, hits=None, tools=None, *, error=None):
        return SystemOutput(
            raw_text="",
            answer=answer,
            error=error,
            retrieved=[h.chunk.citation() for h in hits or []],
            tool_results=tools or [],
        )
