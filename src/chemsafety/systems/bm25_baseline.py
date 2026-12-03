"""Extractive local baseline. No model or API credentials required."""

from chemsafety.agent import Agent


class BM25Baseline(Agent):
    name = "baseline_bm25"

    def __init__(self, settings, tracer, **kwargs):
        super().__init__(settings, tracer, mode=self.name, **kwargs)
