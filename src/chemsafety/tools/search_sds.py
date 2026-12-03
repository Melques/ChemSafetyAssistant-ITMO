"""Read-only BM25 query over local ICSC field chunks; legacy name retained for evaluation."""

from pydantic import BaseModel, Field

from chemsafety.retrieval.bm25 import BM25Index
from chemsafety.schemas import CAS_PATTERN, ScoredChunk
from chemsafety.tools import ToolError


class SearchSDSInput(BaseModel):
    query: str = Field(min_length=3)
    cas: str | None = Field(default=None, pattern=CAS_PATTERN)
    section: int | None = Field(default=None, ge=1, le=16)
    top_k: int = Field(default=5, ge=1, le=20)
    doc_ids: list[str] | None = None
    fields: list[str] | None = None


class SearchSDSOutput(BaseModel):
    hits: list[ScoredChunk]


def search_sds(inp: SearchSDSInput, index: BM25Index | None = None) -> SearchSDSOutput | ToolError:
    """not_found — для указанного cas нет ни одного SDS.

    Пустой hits — документы есть, но ничего не нашлось.
    """
    if index is None:
        return ToolError(code="unavailable", message="Search index is not loaded")
    if inp.cas and not any(c.cas == inp.cas for c in index.chunks):
        return ToolError(code="not_found", message="No document for the requested CAS")
    return SearchSDSOutput(
        hits=index.search(
            inp.query,
            inp.top_k,
            inp.cas,
            inp.section,
            doc_ids=set(inp.doc_ids) if inp.doc_ids is not None else None,
            fields=set(inp.fields) if inp.fields is not None else None,
        )
    )
