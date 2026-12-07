"""Split safety data sheets into their 16 standard sections."""

from dataclasses import dataclass

from chemsafety.parsing.pdf_to_text import PageText


@dataclass
class Section:
    doc_id: str
    number: int
    title: str
    subsection: str | None
    page_start: int
    page_end: int
    text: str


def split_sections(pages: list[PageText]) -> list[Section]:
    raise NotImplementedError
