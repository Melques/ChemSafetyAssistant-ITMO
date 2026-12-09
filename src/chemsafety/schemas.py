"""Shared schemas for source chunks, citations, and structured answers."""

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

CAS_PATTERN = r"^\d{2,7}-\d{2}-\d$"
HCode = Annotated[str, Field(pattern=r"^(EU)?H\d{3}[A-Za-z]*$")]


class Verdict(StrEnum):
    ALLOWED = "allowed"
    RESTRICTED = "restricted"  # Storage is conditional on storage_requirements.
    SEPARATE = "separate"
    NOT_APPLICABLE = "not_applicable"  # The question does not require a compatibility decision.
    INSUFFICIENT_DATA = "insufficient_data"
    REFUSED = "refused"


REFUSAL_VERDICTS = frozenset({Verdict.INSUFFICIENT_DATA, Verdict.REFUSED})


class Citation(BaseModel):
    """Legacy SDS locator or a field/quote locator for an ICSC card or rule."""

    model_config = ConfigDict(extra="forbid")

    doc_id: str
    section: int | None = Field(default=None, ge=1, le=16)
    page: int | None = Field(default=None, ge=1)
    field: str | None = None
    source: str | None = None
    quote: str | None = None

    @model_validator(mode="after")
    def _locator(self) -> "Citation":
        if self.field:
            if not self.source or not self.quote or not self.quote.strip():
                raise ValueError("Field citations require source and a nonempty exact quote")
            if self.section is not None:
                raise ValueError("Do not assign SDS sections to field citations")
        elif self.section is None or self.page is None:
            raise ValueError("Legacy SDS citations require section and page")
        return self


class Chunk(BaseModel):
    """A source passage and its metadata within one section or field."""

    model_config = ConfigDict(
        json_schema_extra={"description": "Фрагмент SDS с метаданными. Не пересекает границу раздела."},
    )

    chunk_id: str
    doc_id: str
    vendor: str
    substance: str
    cas: str | None = Field(default=None, pattern=CAS_PATTERN)
    concentration: str | None = None
    lang: str
    section: int | None = Field(default=None, ge=1, le=16)
    subsection: str | None = None
    page: int | None = Field(default=None, ge=1)
    field: str | None = None
    source: str | None = None
    source_sha256: str | None = None
    text: str

    def citation(self, quote: str | None = None) -> Citation:
        return Citation(
            doc_id=self.doc_id,
            section=self.section,
            page=self.page,
            field=self.field,
            source=self.source,
            quote=quote or self.text,
        )


class DocumentChoice(BaseModel):
    doc_id: str
    name: str
    cas: str
    icsc_number: str
    source: str


class ScoredChunk(BaseModel):
    chunk: Chunk
    score: float


class Answer(BaseModel):
    """Structured assistant response used for API validation and evaluation."""

    # This description is part of the schema sent to the model.
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "description": "Ответ ассистента. Доля ответов, прошедших эту схему, — метрика блока 1.",
        },
    )

    answerable: bool
    verdict: Verdict
    answer: str = Field(min_length=1)
    hazard_classes: list[str] = Field(default_factory=list)
    h_codes: list[HCode] = Field(default_factory=list)
    storage_requirements: list[str] = Field(default_factory=list)
    ppe: list[str] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    clarification_required: bool = False
    candidates: list[DocumentChoice] = Field(default_factory=list)

    @model_validator(mode="after")
    def _refusal_is_consistent(self) -> "Answer":
        if self.answerable == (self.verdict in REFUSAL_VERDICTS):
            raise ValueError(
                "answerable=false ставится вместе с verdict insufficient_data или refused, и только с ними"
            )
        # candidates заполняются пайплайном (resolve), а не моделью;
        # при предметном ответе поле должно быть пустым.
        if self.verdict not in REFUSAL_VERDICTS:
            self.candidates = []
        return self


def parse_answer(text: str) -> tuple[Answer | None, str | None]:
    """Validate the raw model response as JSON without stripping markup or retrying."""
    if not text or not text.strip():
        return None, "empty response"
    try:
        return Answer.model_validate_json(text), None
    except ValidationError as exc:
        return None, str(exc)
