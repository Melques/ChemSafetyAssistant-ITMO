"""Streamlit UI. Run: streamlit run src/chemsafety/app.py"""

from uuid import uuid4

import streamlit as st

from chemsafety.agent import Agent
from chemsafety.config import ROOT, load_settings
from chemsafety.corpus import Corpus, contained_file
from chemsafety.retrieval.bm25 import BM25Index
from chemsafety.schemas import Chunk, ScoredChunk
from chemsafety.tools.compatibility import CARD_RULE_VERSION, VALID_CLASSES, CheckCompatibilityInput
from chemsafety.tracing import Tracer

STORAGE_INPUT_LABELS = {
    "storage_class_a": "Класс хранения первого вещества",
    "storage_class_b": "Класс хранения второго вещества",
    "class_source_a": "Документ и раздел для класса первого вещества",
    "class_source_b": "Документ и раздел для класса второго вещества",
    "storage_mode": "Способ хранения",
    "warehouse_scope_confirmed": "Подтверждение складских условий и проверка исключений TRGS",
    "total_quantity_kg": "Общая масса, кг",
    "risk_assessment_source": "Документ и раздел с оценкой риска",
    "assessment_doc_ids": "Подтверждение, что оценка риска относится к выбранной паре",
}


@st.cache_resource(max_entries=1)
def load_resources(
    csv_path: str,
    csv_mtime: int,
    raw_path: str,
    source_signature: tuple,
    max_chars: int,
    resource_class_ids: tuple[int, ...],
):
    from pathlib import Path

    corpus = Corpus.load(Path(csv_path), Path(raw_path), max_chars)
    return corpus, BM25Index(corpus.chunks)


def render_output(output, *, storage_form_available: bool = False):
    answer = output.answer
    if answer is None:
        st.error("Не удалось получить структурированный ответ.")
        return
    labels = {
        "not_applicable": "Ответ по источникам",
        "insufficient_data": "Недостаточно данных",
        "refused": "Запрос отклонён",
        "allowed": "Совместное хранение разрешено по правилу",
        "restricted": "Требуются условия",
        "separate": "Раздельное хранение",
    }
    st.subheader(labels[answer.verdict])
    missing_storage_inputs = next(
        (
            entry["output"].get("missing_inputs", [])
            for entry in output.tool_results
            if entry["tool"] == "check_compatibility"
        ),
        [],
    )
    if missing_storage_inputs:
        st.text(answer.answer)
        st.markdown("\n".join(
            f"- {STORAGE_INPUT_LABELS[key]}" for key in missing_storage_inputs if key in STORAGE_INPUT_LABELS
        ))
        hint = (
            "Откройте «Уточнить условия хранения» и заполните недостающие поля."
            if storage_form_available
            else "Указать эти данные можно в режиме «Совместное хранение»."
        )
        st.info(hint)
    else:
        # Render source and model text as plain text.
        st.text(answer.answer)
        if answer.clarification_required:
            st.info("Уточните вопрос или выберите нужные карточки в форме и отправьте запрос повторно.")
    for candidate in answer.candidates:
        st.text(f"{candidate.name} · CAS {candidate.cas} · ICSC {candidate.icsc_number} · {candidate.doc_id}")
    if output.error:
        st.warning(output.error)
    citations = answer.citations or output.retrieved or []
    if citations:
        st.subheader("Источники")
        for i, citation in enumerate(citations):
            with st.expander(f"{citation.doc_id} · {citation.field or citation.section}"):
                st.text(citation.quote or "")
                locator = citation.source or ""
                if citation.page:
                    locator += f" · стр. {citation.page}"
                st.caption(locator)
                if citation.source:
                    try:
                        path = contained_file(ROOT / "data/raw", citation.source.removeprefix("data/raw/"))
                        # Send saved source bytes as a download, never execute embedded document HTML.
                        st.download_button(
                            "Скачать исходный документ",
                            path.read_bytes(),
                            file_name=path.name,
                            mime="application/octet-stream",
                            key=f"source-{i}",
                        )
                    except (ValueError, OSError):
                        st.caption("Исходный файл недоступен.")
    with st.expander("JSON и вызовы инструментов"):
        st.json(answer.model_dump(mode="json"))
        st.json(output.tool_results)
    st.download_button(
        "Скачать ответ JSON", answer.model_dump_json(indent=2), "answer.json", mime="application/json"
    )
    st.caption(
        f"Время: {output.latency_s:.2f} с · Токены: "
        f"{output.prompt_tokens + output.completion_tokens} · Стоимость по настройкам: ${output.cost_usd:.6f}"
    )


def card_label(corpus: Corpus, doc_id: str) -> str:
    row = corpus.records[doc_id]
    return f"{row['name']} · CAS {row['cas']} · ICSC {row['icsc_number']}"


def storage_conditions(
    corpus: Corpus, pair: list[str], request_id: str, class_matches: dict
) -> CheckCompatibilityInput | None:
    with st.expander("Уточнить условия хранения"):
        with st.form(f"storage_conditions:{request_id}"):
            classes, sources = [], []
            for i, (doc_id, column) in enumerate(zip(pair, st.columns(2), strict=True)):
                match = class_matches.get(doc_id)
                default_label = f"По карточке · LGK {match['storage_class']}" if match else "Не указан"
                with column:
                    st.text(card_label(corpus, doc_id))
                    classes.append(st.selectbox(
                        "Класс хранения", [None, *sorted(VALID_CLASSES)],
                        format_func=lambda value, label=default_label: value or label,
                        key=f"storage_class:{request_id}:{i}",
                    ))
                    sources.append(st.text_input(
                        "Источник класса (документ и раздел)",
                        placeholder=match["source"] if match else None,
                        key=f"class_source:{request_id}:{i}",
                    ))
            modes = {
                "unknown": "Не указан",
                "non_stationary_containers": "Переносная тара",
                "loose_bulk": "Навалом",
            }
            left, right = st.columns(2)
            storage_mode = left.selectbox("Способ хранения", list(modes), format_func=modes.__getitem__)
            quantity = right.number_input("Общая масса, кг", min_value=0.01, value=None)
            warehouse_scope = st.checkbox("Подтверждено складское хранение, исключения TRGS проверены")
            assessed_risk = st.checkbox("Оценка риска подтвердила увеличение опасности для этой пары")
            risk_source = st.text_input("Источник оценки риска (документ и раздел)")
            if not st.form_submit_button("Проверить с указанными условиями"):
                return None

    return CheckCompatibilityInput(
        storage_class_a=classes[0],
        storage_class_b=classes[1],
        class_source_a=sources[0].strip() or None,
        class_source_b=sources[1].strip() or None,
        storage_mode=storage_mode,
        total_quantity_kg=quantity,
        warehouse_scope_confirmed=warehouse_scope,
        substantial_risk_increase_confirmed=assessed_risk,
        risk_assessment_source=risk_source.strip() or None,
        assessment_doc_ids=pair if assessed_risk else [],
    )


def main() -> None:
    st.set_page_config(page_title="ChemSafety · ICSC", page_icon="🧪", layout="wide")
    st.title("ChemSafety")
    st.caption("Хранение, опасности и средства защиты · ответы с доказательствами из ICSC")
    settings = load_settings()
    raw = settings.paths["raw_sds"] / "ILO"
    try:
        # Rebuild after a source edit or a module reload that replaces Pydantic classes.
        signature = tuple(
            sorted((p.name, p.stat().st_mtime_ns, p.stat().st_size) for p in raw.glob("*.html"))
        )
        corpus, index = load_resources(
            str(settings.paths["substances"]),
            settings.paths["substances"].stat().st_mtime_ns,
            str(raw),
            signature,
            settings.retrieval["chunk_max_chars"],
            (id(Corpus), id(BM25Index), id(Chunk), id(ScoredChunk)),
        )
    except (OSError, ValueError) as exc:
        st.error(str(exc))
        st.info("Пересоберите таблицу: python scripts/parse_ilo_cards.py")
        return
    configured = bool(settings.llm.base_url and settings.llm.model)
    with st.sidebar:
        st.header("Режим работы")
        modes = {
            "Поиск без LLM": "baseline_bm25",
            "V1 · Ответ модели": "v1_rag",
            "V2 · Ответ с проверкой доказательств": "v2_agent",
        }
        available = list(modes) if configured else ["Поиск без LLM"]
        mode = modes[st.selectbox("Пайплайн", available, index=len(available) - 1)]
        st.caption(f"{len(corpus.records)} карточка · {len(corpus.chunks)} фрагментов")
        if not configured:
            st.info(
                "LLM пока не подключена. Доступны поиск и детерминированные инструменты. "
                "Для V1/V2 заполните LLM_BASE_URL, LLM_MODEL и при необходимости LLM_API_KEY в .env."
            )
        st.caption(
            "Правила совместимости пока не дают разрешений: непроверенные пары возвращают "
            "«недостаточно данных». GHS берётся только дословно из карточки."
        )

    task = st.radio("Задача", ("Вопрос по карточкам", "Совместное хранение"), horizontal=True)
    joint_storage = task == "Совместное хранение"
    picker_label = (
        "Выбрать пару (необязательно)" if joint_storage else "Выбрать карточки веществ (необязательно)"
    )
    with st.form("storage_form" if joint_storage else "question_form"):
        if joint_storage:
            question = st.text_input(
                "Названия веществ или вопрос",
                placeholder="Например: можно ли хранить ацетон и этанол вместе?",
                max_chars=8000,
            )
        else:
            question = st.text_area(
                "Ваш вопрос", placeholder="Например: какие СИЗ указаны для CAS 67-64-1?", max_chars=8000
            )
        selected = st.multiselect(
            picker_label,
            list(corpus.records),
            format_func=lambda doc_id: card_label(corpus, doc_id),
            max_selections=2 if joint_storage else None,
        )
        submitted = st.form_submit_button("Проверить" if joint_storage else "Найти ответ", type="primary")

    def run_question(text, doc_ids, compatibility=None):
        run_id = uuid4().hex
        tracer = Tracer(settings.paths["traces"] / f"ui-{run_id}.jsonl", run_id)
        tracer.context = {"system": mode}
        agent = Agent(settings, tracer, mode=mode, corpus=corpus, index=index)
        with st.spinner("Ищу доказательства…"):
            output = agent.answer(text, doc_ids=doc_ids, compatibility=compatibility)
        st.session_state["last_output"] = output
        st.session_state["last_mode"] = mode
        st.session_state["last_task"] = task
        return agent, output

    if submitted and joint_storage:
        st.session_state.pop("storage_request", None)
        st.session_state.pop("storage_class_matches", None)
        st.session_state.pop("last_output", None)
        if len(selected) == 1 or not (selected or question.strip()):
            st.warning("Выберите две карточки или укажите оба вещества в тексте.")
        else:
            text = question.strip() or "Можно ли хранить выбранные вещества вместе?"
            agent, output = run_question(text, selected, CheckCompatibilityInput())
            if any(entry["tool"] == "check_compatibility" for entry in output.tool_results):
                pair = agent.resolver.resolve(text, selected).doc_ids
                st.session_state["storage_request"] = text, pair, agent.tracer.run_id
                st.session_state["storage_class_matches"] = next(
                    (
                        entry["output"]
                        for entry in output.tool_results
                        if entry["tool"] == "resolve_storage_classes"
                    ),
                    {},
                )
    elif submitted:
        run_question(question, selected)

    if joint_storage and (storage_request := st.session_state.get("storage_request")):
        text, pair, request_id = storage_request
        class_matches = st.session_state.get("storage_class_matches", {})
        st.caption("Пара для проверки")
        for doc_id in pair:
            match = class_matches.get(doc_id)
            suffix = f" · LGK {match['storage_class']} по карточке" if match else ""
            st.text(card_label(corpus, doc_id) + suffix)
        output = st.session_state.get("last_output")
        separation_found = (
            st.session_state.get("last_task") == task
            and output
            and any(
                entry["output"].get("rule_version") == CARD_RULE_VERSION
                for entry in output.tool_results
                if entry["tool"] == "check_compatibility"
            )
        )
        if not separation_found:
            conditions = storage_conditions(corpus, pair, request_id, class_matches)
            if conditions:
                run_question(text, pair, conditions)

    if "last_output" in st.session_state and st.session_state.get("last_task", "Вопрос по карточкам") == task:
        if not joint_storage:
            st.caption(f"Режим последнего ответа: {st.session_state['last_mode']}")
        render_output(st.session_state["last_output"], storage_form_available=joint_storage)


if __name__ == "__main__":
    main()
