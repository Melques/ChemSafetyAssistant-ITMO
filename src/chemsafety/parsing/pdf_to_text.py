"""Page-by-page PDF extraction placeholder. Scanned documents require OCR."""

from dataclasses import dataclass
from pathlib import Path


@dataclass
class PageText:
    doc_id: str
    page: int  # Page numbers are one-based, as in the PDF viewer.
    text: str
    is_ocr: bool = False


def extract_pages(pdf_path: Path, doc_id: str) -> list[PageText]:
    raise NotImplementedError
