"""Read literal classification text from ICSC; never infer a complete GHS classification."""

import re

from pydantic import BaseModel, Field, model_validator

from chemsafety.corpus import Corpus
from chemsafety.schemas import CAS_PATTERN, Citation, HCode
from chemsafety.tools import ToolError


class GetGHSInput(BaseModel):
    cas: str | None = Field(default=None, pattern=CAS_PATTERN)
    doc_id: str | None = None

    @model_validator(mode="after")
    def _identity(self):
        if not self.cas and not self.doc_id:
            raise ValueError("CAS or an explicit doc_id is required")
        return self


class GetGHSOutput(BaseModel):
    doc_id: str
    name: str
    classification_text: str
    h_codes: list[HCode]
    # Empty h_codes means not provided literally, never 'no hazard'.
    complete_ghs: bool = False
    citations: list[Citation]


def get_ghs(inp: GetGHSInput, corpus: Corpus | None = None) -> GetGHSOutput | ToolError:
    if corpus is None:
        return ToolError(code="unavailable", message="ICSC corpus is not loaded")
    rows = [
        r
        for r in corpus.records.values()
        if (not inp.cas or r["cas"] == inp.cas) and (not inp.doc_id or r["doc_id"] == inp.doc_id)
    ]
    if not rows:
        return ToolError(code="not_found", message="No matching ICSC document")
    if len(rows) != 1:
        return ToolError(code="ambiguous", message="Choose a specific ICSC document")
    row = rows[0]
    text = row["classification_and_labelling"]
    if not text.strip():
        return ToolError(code="not_found", message="В карточке отсутствует классификация и маркировка.")
    return GetGHSOutput(
        doc_id=row["doc_id"],
        name=row["name"],
        classification_text=text,
        h_codes=sorted(set(re.findall(r"\b(?:EU)?H\d{3}[A-Za-z]*\b", text))),
        citations=[
            Citation(
                doc_id=row["doc_id"], field="classification_and_labelling", source=row["source"], quote=text
            )
        ],
    )
