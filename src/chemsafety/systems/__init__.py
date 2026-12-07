"""Define the systems evaluated by eval.run and their shared output contract."""

import importlib
from dataclasses import dataclass, field
from typing import Protocol

from chemsafety.config import Settings
from chemsafety.schemas import Answer, Citation
from chemsafety.tracing import Tracer


@dataclass
class SystemOutput:
    raw_text: str
    answer: Answer | None
    error: str | None = None
    # None indicates a system without retrieval.
    retrieved: list[Citation] | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    latency_s: float = 0.0
    tool_results: list[dict] = field(default_factory=list)
    # None for deterministic responses. A safe UI fallback must not make an
    # invalid raw model response count as valid JSON in evaluation.
    model_json_valid: bool | None = None


class System(Protocol):
    name: str

    def answer(self, question: str) -> SystemOutput: ...


SYSTEMS = {
    "baseline_closed_book": "chemsafety.systems.closed_book:ClosedBookBaseline",
    "baseline_bm25": "chemsafety.systems.bm25_baseline:BM25Baseline",
    "v1_rag": "chemsafety.systems.rag_v1:RagV1",
    "v2_agent": "chemsafety.systems.agent_v2:AgentV2",
}


def build_system(name: str, settings: Settings, tracer: Tracer) -> System:
    module_name, class_name = SYSTEMS[name].split(":")
    cls = getattr(importlib.import_module(module_name), class_name)
    return cls(settings, tracer)
