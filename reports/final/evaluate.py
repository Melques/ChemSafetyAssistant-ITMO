"""Run the normal evaluator with explicit transport overrides for thinking models.

Generation settings and application source code are unchanged. Overrides are recorded
in the output manifest; latency includes transport retry delays.
"""

import argparse
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from chemsafety.config import load_settings  # noqa: E402
from chemsafety.llm import LLMClient  # noqa: E402
from eval import run  # noqa: E402


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--request-timeout-s", type=float)
    parser.add_argument("--rate-retries", type=int)
    options, forwarded = parser.parse_known_args()
    evaluation = yaml.safe_load(options.config.read_text(encoding="utf-8")).get("evaluation", {})
    if options.request_timeout_s is None:
        options.request_timeout_s = evaluation.get("request_timeout_s", 300)
    if options.rate_retries is None:
        options.rate_retries = evaluation.get("rate_retries", 8)
    if options.request_timeout_s <= 0 or options.rate_retries < 0:
        parser.error("timeout must be positive and retries nonnegative")
    original_init = LLMClient.__init__
    original_run_system = run.run_system

    def init_with_timeout(self, settings, tracer):
        original_init(self, settings, tracer)
        self._client = self._client.with_options(timeout=options.request_timeout_s)

    def run_with_retries(system, items, tracer=None, *, rate_retries=0):
        return original_run_system(system, items, tracer, rate_retries=options.rate_retries)

    LLMClient.__init__ = init_with_timeout
    run.run_system = run_with_retries
    status = run.main(["--config", str(options.config), *forwarded])
    settings = load_settings(options.config)
    if "--final" in forwarded:
        manifest_path = settings.paths["reports"] / "final/manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["transport_overrides"] = {
            "request_timeout_s": options.request_timeout_s,
            "rate_retries": options.rate_retries,
            "application_default_timeout_s": 45,
        }
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
