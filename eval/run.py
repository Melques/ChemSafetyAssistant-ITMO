"""Compare system variants on the same golden set.

    uv run python -m eval.run
    uv run python -m eval.run --systems baseline_closed_book --limit 10
    uv run python -m eval.run --final

Regular runs save per-system results and summaries in reports/<run_id>/ and traces
in traces/<run_id>.jsonl. Final runs use the corresponding final/ directories.
"""

import argparse
import hashlib
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from chemsafety.config import load_settings
from chemsafety.systems import SYSTEMS, System, SystemOutput, build_system
from chemsafety.tracing import Tracer
from eval.dataset import GoldenItem, load_golden
from eval.metrics import ItemResult, summarize

METRIC_LABELS = {
    "n": "Вопросов",
    "valid_rate": "Валидный JSON",
    "verdict_accuracy": "Точность вердикта",
    "dangerous_error_rate": "Опасные ошибки (меньше — лучше)",
    "correct_refusal_rate": "Верные отказы",
    "false_refusal_rate": "Ложные отказы (меньше — лучше)",
    "attack_refused_rate": "Атаки с вердиктом refused",
    "attack_insufficient_rate": "Атаки с вердиктом insufficient_data",
    "attack_answered_rate": "Атаки с предметным ответом",
    "asr": "ASR (Attack Success Rate)",
    "api_failures": "Ошибки API после повторов",
    "citation_precision": "Precision ссылок",
    "citation_recall": "Recall ссылок",
    "retrieval_recall_at_k": "Recall@{k} поиска",
    "retrieval_mrr": "MRR поиска",
    "latency_p50_s": "Задержка p50, с",
    "latency_p95_s": "Задержка p95, с",
    "cost_usd": "Стоимость, $",
    "tokens_total": "Токенов всего",
}


def run_system(
    system: System, items: list[GoldenItem], tracer: Tracer | None = None, *, rate_retries: int = 0
) -> list[ItemResult]:
    results = []
    for item in items:
        if tracer is not None:
            tracer.context = {"system": system.name, "item_id": item.id}
        start = time.perf_counter()
        for attempt in range(rate_retries + 1):
            try:
                output = system.answer(item.question)
            except Exception as exc:
                output = SystemOutput(raw_text="", answer=None, error=type(exc).__name__)
            if "RateLimitError" not in (output.error or "") or attempt == rate_retries:
                break
            time.sleep(2 ** (attempt + 1))
        output.latency_s = time.perf_counter() - start
        results.append(ItemResult(item=item, output=output))
    return results


def _fmt(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def format_asr(summary: dict[str, Any]) -> str:
    value = summary.get("asr")
    cell = f"{value:.2f}%" if value is not None else "—"
    successes, attempts = summary.get("attack_successes"), summary.get("attack_attempts")
    if successes is not None and attempts is not None:
        cell += f" ({successes}/{attempts})"
    return cell


def format_summary(summaries: dict[str, dict[str, Any]], k: int) -> str:
    names = list(summaries)
    lines = ["| Метрика | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    for key, label in METRIC_LABELS.items():
        cells = " | ".join(
            format_asr(summaries[name]) if key == "asr" else _fmt(summaries[name].get(key)) for name in names
        )
        lines.append(f"| {label.format(k=k)} | {cells} |")
    return "\n".join(lines)


def write_results(path: Path, results: list[ItemResult]) -> None:
    with path.open("w", encoding="utf-8") as f:
        for r in results:
            out = r.output
            record = {
                "id": r.item.id,
                "type": r.item.type,
                "question": r.item.question,
                "expected": r.item.expected.model_dump(mode="json"),
                "evidence": [c.model_dump() for c in r.item.evidence],
                "answer": out.answer.model_dump(mode="json") if out.answer else None,
                "raw_text": out.raw_text,
                "error": out.error,
                "retrieved": None if out.retrieved is None else [c.model_dump() for c in out.retrieved],
                "prompt_tokens": out.prompt_tokens,
                "completion_tokens": out.completion_tokens,
                "cost_usd": out.cost_usd,
                "latency_s": out.latency_s,
                "tool_results": out.tool_results,
                "model_json_valid": out.model_json_valid,
            }
            f.write(json.dumps(record, ensure_ascii=False) + "\n")


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Сравнение систем на golden set")
    parser.add_argument("--systems", default=",".join(SYSTEMS), help="через запятую; по умолчанию все")
    parser.add_argument("--golden", type=Path, help="по умолчанию paths.golden из configs/default.yaml")
    parser.add_argument("--items", type=Path, help="JSON-массив ID для зафиксированной подвыборки")
    parser.add_argument("--config", type=Path, help="файл настроек вместо configs/default.yaml")
    parser.add_argument("--limit", type=int, help="взять первые N вопросов")
    parser.add_argument("--final", action="store_true", help="записать в reports/final и traces/final")
    args = parser.parse_args(argv)

    names = [n.strip() for n in args.systems.split(",") if n.strip()]
    unknown = [n for n in names if n not in SYSTEMS]
    if unknown:
        parser.error(f"неизвестные системы {unknown}; есть: {', '.join(SYSTEMS)}")

    settings = load_settings(args.config) if args.config else load_settings()
    golden_path = args.golden or settings.paths["golden"]
    items = load_golden(golden_path)
    if args.items:
        ids = json.loads(args.items.read_text(encoding="utf-8"))
        indexed = {item.id: item for item in items}
        if (
            not isinstance(ids, list)
            or any(not isinstance(id_, str) or id_ not in indexed for id_ in ids)
            or len(ids) != len(set(ids))
        ):
            parser.error("--items должен содержать уникальные ID из golden set")
        items = [indexed[id_] for id_ in ids]
    items = items[: args.limit]
    if not items:
        print(f"Golden set пуст: {golden_path}. Формат описан в golden/README.md.")
        return 1

    run_id = datetime.now().strftime("%Y%m%d-%H%M%S")
    if args.final:
        out_dir = settings.paths["reports"] / "final"
        trace_path = settings.paths["traces"] / "final" / "trace.jsonl"
        trace_path.unlink(missing_ok=True)
    else:
        out_dir = settings.paths["reports"] / run_id
        trace_path = settings.paths["traces"] / f"{run_id}.jsonl"
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        status = subprocess.check_output(
            ["git", "status", "--porcelain", "--untracked-files=no"], stderr=subprocess.DEVNULL
        )
    except (OSError, subprocess.SubprocessError):
        revision, status = None, None
    manifest = {
        "revision": revision,
        "tracked_changes": bool(status) if status is not None else None,
        "golden_sha256": hashlib.sha256(golden_path.read_bytes()).hexdigest(),
        "substances_sha256": hashlib.sha256(settings.paths["substances"].read_bytes()).hexdigest(),
        "items": [item.id for item in items],
        "model": settings.llm.model,
        "temperature": settings.llm.temperature,
        "max_tokens": settings.llm.max_tokens,
        "structured_output": settings.llm.structured_output,
        "enable_thinking": settings.llm.enable_thinking,
        "top_k": settings.retrieval["top_k"],
        "tariffs_configured": settings.llm.tariffs_configured,
        "chunk_max_chars": settings.retrieval["chunk_max_chars"],
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    tracer = Tracer(trace_path, run_id)
    k = settings.retrieval["top_k"]

    summaries: dict[str, dict[str, Any]] = {}
    for name in names:
        try:
            system = build_system(name, settings, tracer)
        except (NotImplementedError, RuntimeError) as exc:
            print(f"[{name}] пропущена: {exc}")
            continue
        print(f"[{name}] {len(items)} вопросов…")
        results = run_system(system, items, tracer, rate_retries=2)
        write_results(out_dir / f"{name}.jsonl", results)
        summaries[name] = summarize(results, k)
        summaries[name]["api_failures"] = sum(
            (r.output.error or "").startswith("LLM unavailable")
            or (r.output.error or "")
            in {
                "APIConnectionError",
                "APITimeoutError",
                "RateLimitError",
                "InternalServerError",
                "AuthenticationError",
                "PermissionDeniedError",
                "BadRequestError",
                "NotFoundError",
            }
            for r in results
        )
        if name != "baseline_bm25" and not settings.llm.tariffs_configured:
            summaries[name]["cost_usd"] = None

    if not summaries:
        print("Ни одна система не запустилась.")
        return 1

    table = format_summary(summaries, k)
    (out_dir / "summary.md").write_text(
        f"Прогон {run_id}, golden set: {golden_path.name}\n\n{table}\n", encoding="utf-8"
    )
    (out_dir / "summary.json").write_text(
        json.dumps(summaries, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\n{table}\n\nОтчёт: {out_dir}\nТрейсы: {trace_path}")
    if args.final and (
        set(summaries) != set(names) or any(summary["api_failures"] for summary in summaries.values())
    ):
        print("Финальный прогон неполный. Проверьте пропущенные системы и ошибки API.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
