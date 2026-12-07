"""Load project settings from YAML and read credentials and tariffs from .env."""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = ROOT / "configs" / "default.yaml"


@dataclass(frozen=True)
class LLMSettings:
    base_url: str
    api_key: str
    model: str
    temperature: float
    max_tokens: int
    structured_output: bool
    price_input_per_1m: float
    price_output_per_1m: float
    enable_thinking: bool | None = None
    tariffs_configured: bool = False


@dataclass(frozen=True)
class Settings:
    llm: LLMSettings
    paths: dict[str, Path]
    retrieval: dict[str, Any]
    agent: dict[str, Any]


def load_settings(config_path: Path | None = None) -> Settings:
    load_dotenv(ROOT / ".env")
    if config_path is None:
        configured_path = os.environ.get("CHEMSAFETY_CONFIG")
        config_path = ROOT / configured_path if configured_path else DEFAULT_CONFIG
    cfg = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    llm = cfg["llm"]
    return Settings(
        llm=LLMSettings(
            base_url=os.environ.get("LLM_BASE_URL", ""),
            api_key=os.environ.get("LLM_API_KEY", ""),
            model=os.environ.get("LLM_MODEL", ""),
            temperature=llm["temperature"],
            max_tokens=llm["max_tokens"],
            structured_output=llm["structured_output"],
            price_input_per_1m=float(os.environ.get("PRICE_INPUT_PER_1M") or 0),
            price_output_per_1m=float(os.environ.get("PRICE_OUTPUT_PER_1M") or 0),
            enable_thinking=llm.get("enable_thinking"),
            tariffs_configured=all(os.environ.get(name) not in (None, "") for name in (
                "PRICE_INPUT_PER_1M", "PRICE_OUTPUT_PER_1M"
            )),
        ),
        paths={name: ROOT / rel for name, rel in cfg["paths"].items()},
        retrieval=cfg["retrieval"],
        agent=cfg["agent"],
    )
