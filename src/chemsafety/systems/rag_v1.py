"""V1: deterministic document selection, BM25 and grounded generation."""

from chemsafety.agent import Agent


class RagV1(Agent):
    name = "v1_rag"

    def __init__(self, settings, tracer, **kwargs):
        super().__init__(settings, tracer, mode=self.name, **kwargs)
