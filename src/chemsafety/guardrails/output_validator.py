"""Verify exact evidence membership; do not claim this proves semantic entailment."""

import re

from chemsafety.schemas import Answer, ScoredChunk, Verdict


def insufficient(message: str) -> Answer:
    return Answer(answerable=False, verdict=Verdict.INSUFFICIENT_DATA, answer=message)


def validate_output(
    answer: Answer,
    retrieved: list[ScoredChunk],
    tool_verdicts: list[Verdict],
    full_records: dict[str, dict[str, str]] | None = None,
) -> Answer:
    if not answer.answerable:
        # A refusal must not carry model-invented instructions or unverified links.
        return insufficient("В найденных источниках недостаточно подтверждённых данных для ответа.")
    if not answer.citations:
        return insufficient("Ответ модели не содержит проверяемых цитат.")
    for citation in answer.citations:
        # 1) Check against retrieved chunks first.
        matching = [
            h.chunk
            for h in retrieved
            if (
                h.chunk.doc_id == citation.doc_id
                and h.chunk.field == citation.field
                and h.chunk.source == citation.source
                and h.chunk.page == citation.page
                and h.chunk.section == citation.section
            )
        ]
        if matching and citation.quote and any(citation.quote in c.text for c in matching):
            continue  # Citation confirmed by a retrieved chunk.
        # 2) If no chunk matched, check against full_record text values.
        if full_records and citation.doc_id in full_records:
            record = full_records[citation.doc_id]
            quote = citation.quote or ""
            # Verify source matches the record's source.
            record_source = record.get("source", "")
            if record_source and citation.source and citation.source != record_source:
                pass  # Source mismatch; fall through to rejection below.
            elif citation.field and quote in str(record.get(citation.field, "")):
                continue  # Citation confirmed by full_record field value.
            elif not citation.field and quote and any(quote in str(val) for val in record.values()):
                continue
        return insufficient("Ссылка или точная цитата модели не подтверждена найденными фрагментами.")
    if answer.verdict != Verdict.NOT_APPLICABLE:
        if not tool_verdicts or any(v != answer.verdict for v in tool_verdicts):
            return insufficient("Вердикт совместимости не подтверждён детерминированным инструментом.")
    if not tool_verdicts and re.search(
        r"(?:можно|разреш\w*|допустим\w*).{0,50}(?:вместе|совместн)|"
        r"(?:вместе|совместн).{0,50}(?:разреш\w*|допустим\w*)|"
        r"храните\s+вместе|can\s+be\s+stored\s+together",
        answer.answer,
        re.I,
    ):
        return insufficient("Текст ответа содержит неподтверждённое разрешение совместного хранения.")
    evidence = "\n".join(c.quote or "" for c in answer.citations)
    literal_codes = set(re.findall(r"\b(?:EU)?H\d{3}[A-Za-z]*\b", evidence))
    if not set(answer.h_codes) <= literal_codes:
        return insufficient("H-коды отсутствуют в процитированном источнике.")
    # These structured lists must be extractive, unlike the free-form summary.
    for value in (*answer.hazard_classes, *answer.storage_requirements, *answer.ppe):
        if not value.strip() or value not in evidence:
            return insufficient("Структурированное поле ответа не является цитатой из доказательств.")
    return answer
