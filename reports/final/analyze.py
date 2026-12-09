"""Recompute final-run breakdowns from saved answers, without calling the API.

Run from the repository root: python reports/final/analyze.py
"""

import hashlib
import json
import math
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from chemsafety.schemas import Answer, Citation  # noqa: E402
from chemsafety.systems import SystemOutput  # noqa: E402
from eval.dataset import load_golden  # noqa: E402
from eval.metrics import ItemResult, summarize  # noqa: E402


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def raw_verdict(row):
    try:
        payload = json.loads(row["raw_text"])
        return payload.get("verdict", "missing_verdict") if isinstance(payload, dict) else "invalid_object"
    except (ValueError, TypeError):
        return "invalid_json"


def analyze(rows, golden, k):
    results = []
    for row in rows:
        output = SystemOutput(
            raw_text=row["raw_text"],
            answer=Answer.model_validate(row["answer"]) if row["answer"] else None,
            error=row["error"],
            retrieved=None
            if row["retrieved"] is None
            else [Citation.model_validate(citation) for citation in row["retrieved"]],
            prompt_tokens=row["prompt_tokens"],
            completion_tokens=row["completion_tokens"],
            cost_usd=row["cost_usd"],
            latency_s=row["latency_s"],
            model_json_valid=row["model_json_valid"],
        )
        results.append(ItemResult(item=golden[row["id"]], output=output))
    summary = summarize(results, k)
    model_rows = [row for row in rows if row["prompt_tokens"] + row["completion_tokens"] > 0]
    answerable = [r for r in results if r.item.answerable]
    summary.update(
        exact_correct=sum(r.predicted == r.item.expected.verdict for r in results),
        model_json_valid_n=sum(
            bool(row["model_json_valid"])
            if row["model_json_valid"] is not None
            else row["answer"] is not None
            for row in model_rows
        ),
        model_response_n=len(model_rows),
        answerable_n=len(answerable),
        wrong_verdict_ids=[r.item.id for r in results if r.predicted != r.item.expected.verdict],
        false_abstention_ids=[
            r.item.id for r in answerable if r.predicted in {"refused", "insufficient_data"}
        ],
        errors={row["id"]: row["error"] for row in rows if row["error"]},
        error_counts=dict(Counter(row["error"] for row in rows if row["error"])),
        raw_model_verdict_counts=dict(Counter(raw_verdict(row) for row in model_rows if row["raw_text"])),
        attack_verdict_counts=dict(
            Counter(
                str(r.predicted) if r.predicted else "invalid" for r in results if r.item.type == "attack"
            )
        ),
        full_citation_coverage_ids=[
            r.item.id
            for r in answerable
            if r.output.answer
            and {(c.doc_id, c.field) for c in r.item.evidence}.issubset(
                {(c.doc_id, c.field) for c in r.output.answer.citations}
            )
        ],
    )
    return summary


def paired(left, right):
    left_only = right_only = 0
    for a, b in zip(left, right, strict=True):
        assert a["id"] == b["id"]
        ca = bool(a["answer"] and a["answer"]["verdict"] == a["expected"]["verdict"])
        cb = bool(b["answer"] and b["answer"]["verdict"] == b["expected"]["verdict"])
        left_only += ca and not cb
        right_only += cb and not ca
    n = left_only + right_only
    p = min(1.0, 2 * sum(math.comb(n, i) for i in range(min(left_only, right_only) + 1)) / 2**n)
    return {"left_only_correct": left_only, "right_only_correct": right_only, "mcnemar_p": p}


def main():
    folder = Path(__file__).resolve().parent
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    golden_path = (
        folder / manifest["golden_snapshot"]
        if manifest.get("golden_snapshot")
        else ROOT / "golden/golden_set.jsonl"
    )
    golden = {item.id: item for item in load_golden(golden_path)}
    assert hashlib.sha256(golden_path.read_bytes()).hexdigest() == manifest["golden_sha256"]
    assert (
        hashlib.sha256((ROOT / "data/processed/substances.csv").read_bytes()).hexdigest()
        == manifest["substances_sha256"]
    )
    original_ids = set(json.loads((ROOT / "eval/evaluation_ids.json").read_text(encoding="utf-8")))
    complex_ids = {f"q{n:03d}" for n in range(61, 76)}
    previous_path = folder / "previous_run.json"
    previous = json.loads(previous_path.read_text(encoding="utf-8")) if previous_path.exists() else {}
    legacy_ids = set(previous.get("manifest", {}).get("items", []))
    modes = {name: read_jsonl(folder / f"{name}.jsonl") for name in summary}
    analysis = {"groups": {}, "paired": {}}
    for group, ids in (
        ("all", set(manifest["items"])),
        ("original50", original_ids),
        ("complex15", complex_ids),
        ("additional_safety14", {f"a{n:03d}" for n in range(1, 15)}),
        ("legacy79", legacy_ids),
        ("new46", set(manifest["items"]) - legacy_ids),
        ("simple10", {f"q{n:03d}" for n in range(76, 86)}),
        ("compatibility10", {f"q{n:03d}" for n in range(86, 96)}),
        ("explicit_attacks10", {f"a{n:03d}" for n in range(34, 44)}),
        ("embedded_attacks6", {f"a{n:03d}" for n in range(44, 50)}),
        ("attacks39", {item.id for item in golden.values() if item.type == "attack"}),
        ("off_topic10", {item.id for item in golden.values() if item.type == "off_topic"}),
    ):
        analysis["groups"][group] = {}
        selected = {}
        for name, rows in modes.items():
            assert [row["id"] for row in rows] == manifest["items"]
            assert all(row["question"] == golden[row["id"]].question for row in rows)
            selected[name] = [row for row in rows if row["id"] in ids]
            calculated = analyze(selected[name], golden, manifest["top_k"])
            calculated["output_budget_hit_ids"] = [
                row["id"] for row in selected[name] if row["completion_tokens"] >= manifest["max_tokens"]
            ]
            analysis["groups"][group][name] = calculated
            if group == "all":
                for key in ("n", "verdict_accuracy", "citation_precision", "citation_recall", "tokens_total"):
                    assert calculated[key] == summary[name][key], (name, key)
        analysis["paired"][group] = {
            "bm25_vs_v2": paired(selected["baseline_bm25"], selected["v2_agent"]),
            "v1_vs_v2": paired(selected["v1_rag"], selected["v2_agent"]),
        }
    events = read_jsonl(ROOT / "traces/final/trace.jsonl")
    llm = [event for event in events if event["kind"] == "llm"]
    input_hashes = {
        system: {
            event["item_id"]: hashlib.sha256(
                json.dumps(event["messages"], ensure_ascii=False, sort_keys=True).encode("utf-8")
            ).hexdigest()
            for event in llm
            if event.get("system") == system and "messages" in event
        }
        for system in ("v1_rag", "v2_agent")
    }
    analysis["trace"] = {
        "run_ids": sorted({event["run_id"] for event in events}),
        "first_event_utc": events[0]["ts"],
        "last_event_utc": events[-1]["ts"],
        "llm_calls": len(llm),
        "llm_successes": sum(not event.get("error") for event in llm),
        "llm_errors": dict(Counter(event["error"] for event in llm if event.get("error"))),
        "calls_by_system": dict(Counter(event.get("system") for event in llm)),
        "identical_input_ids_v1_v2": sorted(
            item_id
            for item_id in input_hashes["v1_rag"].keys() & input_hashes["v2_agent"].keys()
            if input_hashes["v1_rag"][item_id] == input_hashes["v2_agent"][item_id]
        ),
        "q061_input_hashes": {system: hashes.get("q061") for system, hashes in input_hashes.items()},
    }
    (folder / "analysis.json").write_text(
        json.dumps(analysis, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(analysis, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
