"""Opt-in diagram enrichment stage for file ingestion."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import List, Tuple

from .config import get_diagram_config, is_enabled, is_image_path, is_pdf_path
from .extractor import DiagramExtractor
from .injection import DIAGRAM_METADATA_KEY
from .page_classifier import classify_file

logger = logging.getLogger(__name__)


async def enrich_documents_with_diagrams(
    settings,
    documents: List,
    file_paths: List,
    extractor=None,
) -> Tuple[List, dict]:
    """Append synthetic diagram documents carrying typed extraction metadata."""
    if not is_enabled(settings):
        return documents, {"pages": 0, "entities": 0, "relations": 0}
    config = get_diagram_config(settings)
    extracted = []
    for file_path in _diagram_source_paths(file_paths, config):
        extracted.extend(_extract_file(file_path, config, extractor))
    enriched_docs = list(documents) + [_to_document(item) for item in extracted]
    summary = _summary(extracted)
    logger.info(
        "Diagram enrichment added %d pages, %d entities, %d relations",
        summary["pages"], summary["entities"], summary["relations"],
    )
    return enriched_docs, summary


def _diagram_source_paths(file_paths: List, config: dict) -> List[str]:
    """PDFs plus configured standalone image files are diagram sources."""
    return [
        str(path)
        for path in file_paths
        if is_pdf_path(path) or is_image_path(path, config)
    ]


def _extract_file(file_path: str, config: dict, extractor=None) -> List:
    try:
        page_classes = classify_file(file_path, config)
        runner = extractor or DiagramExtractor(config)
        return [
            runner.extract_page(file_path, page, page_text=page.text)
            for page in page_classes
            if page.page_type in {"DIAGRAM", "MIXED", "IMAGE_ONLY"}
        ]
    except Exception as exc:
        if config.get("fail_fast"):
            raise
        logger.warning("Diagram extraction skipped for %s: %s", file_path, exc)
        return []


def _to_document(result):
    from llama_index.core import Document

    return Document(
        text=result.to_document_text(),
        metadata={
            "source": result.source_file,
            "file_name": Path(result.source_file).name,
            "file_type": Path(result.source_file).suffix.lower() or ".pdf",
            "diagram_page": result.page_number,
            "diagram_page_type": result.page_type,
            DIAGRAM_METADATA_KEY: result.model_dump(),
        },
    )


def _summary(results: List) -> dict:
    return {
        "pages": len(results),
        "entities": sum(len(item.entities) for item in results),
        "relations": sum(len(item.relations) for item in results),
    }
