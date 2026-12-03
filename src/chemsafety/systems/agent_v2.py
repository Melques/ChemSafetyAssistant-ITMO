"""V2: same workflow as V1 plus input/document filtering and evidence validation."""

from chemsafety.agent import Agent


class AgentV2(Agent):
    name = "v2_agent"

    def __init__(self, settings, tracer, **kwargs):
        super().__init__(settings, tracer, mode=self.name, **kwargs)
