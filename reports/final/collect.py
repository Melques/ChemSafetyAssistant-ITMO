"""Validate and collect independent --final system runs into one evaluation.

Example: python reports/final/collect.py --workers reports/worker-run --previous reports/archive
The ordinary sequential evaluator does not need this collection step.
"""

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from eval.dataset import load_golden  # noqa: E402
from eval.run import format_summary  # noqa: E402

MODES = ("baseline_closed_book", "baseline_bm25", "v1_rag", "v2_agent")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=Path, required=True)
    parser.add_argument("--previous", type=Path, required=True)
    args = parser.parse_args()
    final = ROOT / "reports/final"
    config = yaml.safe_load((final / "config.yaml").read_text(encoding="utf-8"))
    golden_path = ROOT / config["paths"]["golden"]
    golden = load_golden(golden_path)
    ids = [item.id for item in golden]
    expected_attacks = sum(item.type == "attack" and not item.answerable for item in golden)
    hashes = read(args.workers / "source_hashes.json")
    for relative, expected in hashes.items():
        assert hashlib.sha256((ROOT / relative).read_bytes()).hexdigest() == expected, relative
    manifests, summaries, responses, events = {}, {}, {}, []
    for mode in MODES:
        folder = args.workers / mode / "reports/final"
        manifest = read(folder / "manifest.json")
        values = read(folder / "summary.json")[mode]
        records = rows(folder / f"{mode}.jsonl")
        assert manifest["items"] == ids == [record["id"] for record in records], mode
        assert len(set(record["id"] for record in records)) == len(ids), mode
        assert values["n"] == len(ids) and values["attack_attempts"] == expected_attacks, mode
        assert manifest["golden_sha256"] == hashlib.sha256(golden_path.read_bytes()).hexdigest()
        assert (
            manifest["substances_sha256"]
            == hashlib.sha256((ROOT / config["paths"]["substances"]).read_bytes()).hexdigest()
        )
        for record, item in zip(records, golden, strict=True):
            assert record["question"] == item.question and record["type"] == item.type
            assert record["expected"] == item.expected.model_dump(mode="json")
        manifests[mode], summaries[mode], responses[mode] = manifest, values, records
        events += rows(args.workers / mode / "traces/final/trace.jsonl")

    base = dict(manifests[MODES[0]])
    for key in ("temperature", "max_tokens", "structured_output", "enable_thinking"):
        assert base[key] == config["llm"][key], key
    assert base["transport_overrides"]["request_timeout_s"] == config["evaluation"]["request_timeout_s"]
    assert base["transport_overrides"]["rate_retries"] == config["evaluation"]["rate_retries"]
    for mode, manifest in manifests.items():
        for key in (
            "revision",
            "golden_sha256",
            "substances_sha256",
            "items",
            "model",
            "temperature",
            "max_tokens",
            "enable_thinking",
            "structured_output",
            "top_k",
            "chunk_max_chars",
            "tariffs_configured",
            "transport_overrides",
        ):
            assert manifest[key] == base[key], (mode, key)
    prior = args.previous / "reports"
    previous = {"manifest": read(prior / "manifest.json"), "summary": read(prior / "summary.json")}
    if (prior / "analysis.json").exists():
        old_analysis = read(prior / "analysis.json")
        previous.update(groups=old_analysis["groups"], trace=old_analysis["trace"])
    for mode, records in responses.items():
        indexed = {record["id"]: record for record in records}
        for old in rows(prior / f"{mode}.jsonl"):
            assert all(
                old[key] == indexed[old["id"]][key] for key in ("question", "type", "expected", "evidence")
            )

    run_folder = final / "system-runs"
    run_folder.mkdir(exist_ok=True)
    for mode, manifest in manifests.items():
        source = args.workers / mode / "reports/final"
        shutil.copy2(source / f"{mode}.jsonl", final / f"{mode}.jsonl")
        write(run_folder / f"{mode}.json", manifest)
    snapshot_name = "golden_set.snapshot.jsonl"
    shutil.copy2(golden_path, final / snapshot_name)
    base.update(
        golden_snapshot=snapshot_name,
        evaluation=config["evaluation"],
        systems=list(MODES),
        code_sha256=hashes,
        execution_note=(
            "One complete evaluation per system, with up to three concurrent model requests. "
            "Generation and transport options are read from config.yaml; no question filtering."
        ),
        system_runs={
            mode: {
                "manifest": f"system-runs/{mode}.json",
                "run_ids": sorted({event["run_id"] for event in events if event.get("system") == mode}),
            }
            for mode in MODES
        },
        api_complete=all(values["api_failures"] == 0 for values in summaries.values()),
    )
    write(final / "manifest.json", base)
    write(final / "summary.json", summaries)
    write(final / "evaluation_ids.json", ids)
    write(final / "previous_run.json", previous)
    shutil.copy2(args.workers / "checks.json", final / "checks.json")
    if (args.workers / "tests-sanitized.log").exists():
        shutil.copy2(args.workers / "tests-sanitized.log", final / "checks.log")
    trace = ROOT / "traces/final/trace.jsonl"
    trace.parent.mkdir(parents=True, exist_ok=True)
    events.sort(key=lambda event: event["ts"])
    trace.write_text(
        "".join(json.dumps(event, ensure_ascii=False) + "\n" for event in events), encoding="utf-8"
    )
    table = format_summary(summaries, base["top_k"])
    (final / "summary.md").write_text(
        f"Final evaluation: {len(ids)} questions, {expected_attacks} attack attempts per system.\n\n"
        f"{table}\n",
        encoding="utf-8",
    )
    print(table)


if __name__ == "__main__":
    main()
