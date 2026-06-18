"""Cheap deterministic PDF page classification."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Dict, List

from .config import is_image_path, is_pdf_path
from .models import PageClassification

logger = logging.getLogger(__name__)


def classify_file(file_path: str, config: Dict) -> List[PageClassification]:
    """Classify any supported diagram source (PDF pages or a single image)."""
    if is_pdf_path(file_path):
        return classify_pdf_pages(file_path, config)
    if is_image_path(file_path, config):
        return [_classify_image(file_path)]
    return []


def _classify_image(file_path: str) -> PageClassification:
    """A standalone image is treated as one DIAGRAM page (no text layer)."""
    return PageClassification(
        page_number=1,
        page_type="DIAGRAM",
        text_chars=0,
        text="",
        image_count=1,
        confidence=0.6,
        reason="standalone image file",
    )


def classify_pdf_pages(file_path: str, config: Dict) -> List[PageClassification]:
    """Classify PDF pages using text density and image count."""
    if Path(file_path).suffix.lower() != ".pdf":
        return []
    try:
        import fitz  # PyMuPDF
    except ImportError as exc:
        raise RuntimeError("Install flexible-graphrag[diagram] for PDF page classification") from exc

    pages: List[PageClassification] = []
    with fitz.open(file_path) as doc:
        for index, page in enumerate(doc):
            text = page.get_text("text") or ""
            image_count = len(page.get_images(full=True))
            pages.append(_classify_page(index + 1, text, image_count, config))
    return pages


def _classify_page(page_number: int, text: str, image_count: int, config: Dict) -> PageClassification:
    text_chars = len(text.strip())
    text_min = int(config.get("text_min_chars", 500))
    diagram_max = int(config.get("diagram_text_max_chars", 180))

    if text_chars == 0 and image_count > 0:
        return PageClassification(
            page_number=page_number,
            page_type="IMAGE_ONLY",
            text_chars=text_chars,
            text=text,
            image_count=image_count,
            confidence=0.55,
        )
    if image_count > 0 and text_chars <= diagram_max:
        return PageClassification(
            page_number=page_number,
            page_type="DIAGRAM",
            text_chars=text_chars,
            text=text,
            image_count=image_count,
            confidence=0.8,
        )
    if image_count > 0 and text_chars < text_min:
        return PageClassification(
            page_number=page_number,
            page_type="MIXED",
            text_chars=text_chars,
            text=text,
            image_count=image_count,
            confidence=0.65,
        )
    return PageClassification(
        page_number=page_number,
        page_type="TEXT",
        text_chars=text_chars,
        text=text,
        image_count=image_count,
        confidence=0.7,
    )
