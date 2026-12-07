"""Storage-log stubs for proposing and confirming a write to data/processed/storage_log.sqlite.

The agent proposes a draft. The UI confirms the write after human approval.
"""

from datetime import datetime

from pydantic import BaseModel, Field

from chemsafety.schemas import CAS_PATTERN, Citation
from chemsafety.tools import ToolError


class StorageEntryProposal(BaseModel):
    substance: str
    cas: str = Field(pattern=CAS_PATTERN)
    location: str
    quantity: str
    justification: str
    citations: list[Citation]


class PendingAction(BaseModel):
    action_id: str
    proposal: StorageEntryProposal
    created_at: datetime


def propose_storage_entry(proposal: StorageEntryProposal) -> PendingAction | ToolError:
    """Save a draft for review without writing to the storage log."""
    raise NotImplementedError


def confirm_storage_entry(action_id: str, approved_by: str) -> None:
    """Write a human-approved entry to the storage log."""
    raise NotImplementedError
