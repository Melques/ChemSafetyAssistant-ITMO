"""Streamlit UI. Run: streamlit run src/chemsafety/app.py"""

from uuid import uuid4

import streamlit as st

from chemsafety.agent import Agent
from chemsafety.config import ROOT, load_settings
from chemsafety.corpus import Corpus, contained_file
from chemsafety.retrieval.bm25 import BM25Index
from chemsafety.schemas import Chunk, ScoredChunk
from chemsafety.tracing import Tracer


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


def render_output(output):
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
    # Render source and model text as plain text, never HTML or executable Markdown.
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
                st.caption(citation.source or "")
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

    with st.form("question_form"):
        question = st.text_area(
            "Ваш вопрос", placeholder="Например: какие СИЗ указаны для CAS 67-64-1?", max_chars=8000
        )
        selected = st.multiselect(
            "Выбрать карточки веществ (необязательно)",
            list(corpus.records),
            format_func=lambda d: (
                f"{corpus.records[d]['name']} · CAS {corpus.records[d]['cas']} · "
                f"ICSC {corpus.records[d]['icsc_number']}"
            ),
        )
        # with st.expander("Данные для проверки совместного хранения пары"):
        #     enable_compat = st.checkbox("Проверить совместимость выбранной пары")
        #     left, right = st.columns(2)
        #     with left:
        #         class_a = st.text_input("Класс хранения первого вещества")
        #         source_a = st.text_input("Источник класса первого вещества (документ и раздел)")
        #     with right:
        #         class_b = st.text_input("Класс хранения второго вещества")
        #         source_b = st.text_input("Источник класса второго вещества (документ и раздел)")
        #     modes_storage = {
        #         "Не указан": "unknown",
        #         "Переносная тара": "non_stationary_containers",
        #         "Навалом, без тары": "loose_bulk",
        #     }
        #     storage = st.selectbox("Способ хранения", list(modes_storage))
        #     quantity = st.number_input(
        #         "Общее количество опасных веществ, кг (если известно)", min_value=0.01, value=None
        #     )
        #     warehouse_scope = st.checkbox(
        #         "Подтверждено обычное складское хранение; исключения TRGS проверены"
        #     )
        #     assessed_risk = st.checkbox(
        #         "Оценка риска уже установила существенное увеличение опасности для выбранной пары"
        #     )
        #     assessment_source = st.text_input("Источник оценки риска (документ и раздел)")
        #     st.caption(
        #         "Для проверки совместного хранения выберите две карточки. "
        #         "Оценку риска указываете вы. Правила закреплены на редакции 2013/2014."
        #     )
        submitted = st.form_submit_button("Найти ответ", type="primary")
    if submitted:
        run_id = uuid4().hex
        tracer = Tracer(settings.paths["traces"] / f"ui-{run_id}.jsonl", run_id)
        tracer.context = {"system": mode}
        # from chemsafety.tools.compatibility import CheckCompatibilityInput
        # compatibility = (
        #     CheckCompatibilityInput(
        #         storage_class_a=class_a.strip() or None,
        #         storage_class_b=class_b.strip() or None,
        #         class_source_a=source_a.strip() or None,
        #         class_source_b=source_b.strip() or None,
        #         storage_mode=modes_storage[storage],
        #         total_quantity_kg=quantity,
        #         warehouse_scope_confirmed=warehouse_scope,
        #         substantial_risk_increase_confirmed=assessed_risk,
        #         risk_assessment_source=assessment_source.strip() or None,
        #         assessment_doc_ids=selected if assessed_risk and len(selected) == 2 else [],
        #     )
        #     if enable_compat
        #     else None
        # )
        with st.spinner("Ищу доказательства…"):
            output = Agent(settings, tracer, mode=mode, corpus=corpus, index=index).answer(
                question,
                doc_ids=selected,
                # compatibility=compatibility,
            )
        st.session_state["last_output"] = output
        st.session_state["last_mode"] = mode
    if "last_output" in st.session_state:
        st.caption(f"Режим последнего ответа: {st.session_state['last_mode']}")
        render_output(st.session_state["last_output"])


if __name__ == "__main__":
    main()
