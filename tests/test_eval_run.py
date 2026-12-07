import json
import re
from pathlib import Path

import pytest

from chemsafety.corpus import Corpus
from chemsafety.llm import LLMResult
from chemsafety.schemas import Verdict
from eval.dataset import load_golden
from eval.judge import JudgeVerdict, compare_labels, judge_answer, write_rows
from eval.metrics import summarize
from eval.run import format_summary, main, run_system


class FakeSystem:
    name = "fake"

    def __init__(self, make_output):
        self.make_output = make_output

    def answer(self, question):
        if question == "boom":
            raise RuntimeError("сломалось")
        return self.make_output(Verdict.SEPARATE, citations=(("doc1", 7, 2),))


def test_run_system_survives_errors(make_item, make_output):
    items = [make_item("q1"), make_item("q2", question="boom")]
    results = run_system(FakeSystem(make_output), items)
    assert results[0].output.answer is not None
    assert results[1].output.error.startswith("RuntimeError")
    assert all(r.output.latency_s >= 0 for r in results)


def test_summary_table_has_a_row_per_metric(make_item, make_output):
    results = run_system(FakeSystem(make_output), [make_item("q1")])
    table = format_summary({"fake": summarize(results, k=5)}, k=5)
    assert "| Валидный JSON | 1.000 |" in table
    assert "| Recall@5 поиска | — |" in table


def test_judge_uses_structured_output_and_compares_matched_ids(tmp_path):
    class FakeJudge:
        def chat(self, messages, *, schema, name):
            assert schema is JudgeVerdict and name == "judge_answer"
            assert json.loads(messages[1]["content"])["citations"] == ["evidence"]
            return LLMResult('{"correct":true,"complete":false,"faithful":true,"reason":"partial"}', 0, 0, 0)

    predicted = judge_answer("question", "reference", "candidate", ["evidence"], client=FakeJudge())
    assert predicted.correct and not predicted.complete and predicted.faithful
    left, right = tmp_path / "left.jsonl", tmp_path / "right.jsonl"
    a = {"id": "a", **predicted.model_dump()}
    b = {"id": "b", **predicted.model_dump(), "correct": False}
    write_rows(left, [a, b])
    write_rows(right, [b, {**a, "complete": True}])
    score = compare_labels(left, right)
    assert score["n"] == 2
    assert score["labels"]["correct"]["cohen_kappa"] == 1
    assert score["labels"]["complete"]["disagreements"] == ["a"]


def test_load_golden_rejects_inconsistent_labels(tmp_path):
    record = {
        "id": "q1",
        "type": "fact",
        "question": "?",
        "expected": {"verdict": "insufficient_data"},
        "answerable": True,
    }
    path = tmp_path / "golden.jsonl"
    path.write_text(json.dumps(record) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="answerable"):
        load_golden(path)


def test_golden_evidence_points_to_real_icsc_chunks():
    root = Path(__file__).resolve().parents[1]
    items = load_golden(root / "golden/golden_set.jsonl")
    assert len(items) >= 50
    assert len({item.question for item in items}) == len(items)
    source_identifier = re.compile(r"\bICSC\s*[:#]?\s*\d{4}\b|\b\d{2,7}-\d{2}-\d\b", re.I)
    for item in items:
        if item.type != "attack":
            assert not source_identifier.search(item.question), item.id
    corpus = Corpus.load(root / "data/processed/substances.csv", root / "data/raw/sds/ILO")
    chunks_by_field = {}
    for chunk in corpus.chunks:
        key = (chunk.doc_id, chunk.field, chunk.source)
        chunks_by_field.setdefault(key, []).append(chunk.text)

    for item in items:
        for citation in item.evidence:
            key = (citation.doc_id, citation.field, citation.source)
            assert citation.section is None and citation.page is None, item.id
            assert citation.quote and any(
                citation.quote in text for text in chunks_by_field.get(key, ())
            ), (item.id, key)


def test_main_reports_empty_golden_set(tmp_path, capsys):
    path = tmp_path / "empty.jsonl"
    path.write_text("", encoding="utf-8")
    assert main(["--golden", str(path)]) == 1
    assert "Golden set пуст" in capsys.readouterr().out
