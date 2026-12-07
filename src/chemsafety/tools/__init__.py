"""Agent tools with typed inputs, outputs, and errors. See docs/architecture.md."""

from typing import Literal

from pydantic import BaseModel


class ToolError(BaseModel):
    code: Literal["not_found", "ambiguous", "invalid_input", "unavailable"]
    message: str
