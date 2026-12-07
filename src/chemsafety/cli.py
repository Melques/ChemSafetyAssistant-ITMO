"""CLI over the same workflow used by Streamlit and evaluation."""

import argparse
import json
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError

from chemsafety.config import load_settings
from chemsafety.systems import SYSTEMS, build_system
from chemsafety.tools.compatibility import CheckCompatibilityInput
from chemsafety.tracing import Tracer


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="ICSC assistant: exact source evidence and bounded tools")
    parser.add_argument("question")
    parser.add_argument("--system", choices=SYSTEMS, default="v2_agent")
    parser.add_argument("--doc-id", action="append", default=[], help="Repeat to select multiple ICSC cards")
    parser.add_argument("--compatibility-json", type=Path, help="JSON matching CheckCompatibilityInput")
    parser.add_argument(
        "--details", action="store_true", help="Include raw output, retrieval and tool traces"
    )
    args = parser.parse_args(argv)
    settings = load_settings()
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    tracer = Tracer(settings.paths["traces"] / f"cli-{run_id}.jsonl", run_id)
    tracer.context = {"system": args.system}
    try:
        system = build_system(args.system, settings, tracer)
        if args.system == "baseline_closed_book":
            if args.doc_id or args.compatibility_json:
                parser.error("Closed-book baseline does not accept documents or tools")
            output = system.answer(args.question)
        else:
            compatibility = (
                CheckCompatibilityInput.model_validate_json(
                    args.compatibility_json.read_text(encoding="utf-8-sig")
                )
                if args.compatibility_json
                else None
            )
            output = system.answer(args.question, doc_ids=args.doc_id, compatibility=compatibility)
    except (ValueError, OSError, RuntimeError, ValidationError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    if args.details:
        print(
            json.dumps(
                asdict(output), ensure_ascii=False, indent=2, default=lambda x: x.model_dump(mode="json")
            )
        )
    elif output.answer:
        print(output.answer.model_dump_json(indent=2))
    else:
        print(json.dumps({"error": output.error}, ensure_ascii=False))
    print(f"Trace: {tracer.path}", file=sys.stderr)
    return 1 if output.error or output.answer is None else 0


if __name__ == "__main__":
    raise SystemExit(main())
