"""Diagram extraction configuration helpers."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Set


DEFAULT_ENTITY_TYPES = ["NetworkSwitch", "CoreSwitch", "TLC", "TSS", "Site", "Zone"]
DEFAULT_RELATION_TYPES = ["connects_to", "uplinks_to", "located_at"]
DEFAULT_IMAGE_EXTENSIONS = [".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp"]


def get_diagram_config(settings) -> Dict[str, Any]:
    """Merge explicit DIAGRAM_EXTRACTION_* fields with the JSON blob."""
    cfg = dict(getattr(settings, "diagram_extraction_config", None) or {})
    cfg.setdefault("enabled", getattr(settings, "diagram_extraction_enabled", False))
    cfg.setdefault("provider", getattr(settings, "diagram_extraction_provider", "anthropic"))
    cfg.setdefault("model", getattr(settings, "diagram_extraction_model", "claude-sonnet-4-5-20250929"))
    cfg.setdefault("dpi", getattr(settings, "diagram_extraction_dpi", 250))
    cfg.setdefault("whole_page_dpi", getattr(settings, "diagram_extraction_whole_page_dpi", 120))
    cfg.setdefault("tile_rows", getattr(settings, "diagram_extraction_tile_rows", 2))
    cfg.setdefault("tile_cols", getattr(settings, "diagram_extraction_tile_cols", 2))
    cfg.setdefault("tile_overlap", getattr(settings, "diagram_extraction_tile_overlap", 0.15))
    cfg.setdefault("max_tiles_per_page", getattr(settings, "diagram_extraction_max_tiles_per_page", 12))
    cfg.setdefault("confidence_threshold", getattr(settings, "diagram_extraction_confidence_threshold", 0.65))
    cfg.setdefault("confidence_property", getattr(settings, "diagram_extraction_confidence_property", "confidence"))
    cfg.setdefault("query_min_confidence", getattr(settings, "diagram_extraction_query_min_confidence", None))
    cfg.setdefault("text_min_chars", getattr(settings, "diagram_detection_text_min_chars", 500))
    cfg.setdefault("diagram_text_max_chars", getattr(settings, "diagram_detection_diagram_text_max_chars", 180))
    cfg.setdefault("image_only_text_max_chars", getattr(settings, "diagram_detection_image_only_text_max_chars", 20))
    cfg.setdefault("verification_samples", getattr(settings, "diagram_extraction_verification_samples", 1))
    cfg.setdefault("fail_fast", getattr(settings, "diagram_extraction_fail_fast", False))
    cfg.setdefault("entity_types", DEFAULT_ENTITY_TYPES)
    cfg.setdefault("relation_types", DEFAULT_RELATION_TYPES)
    cfg.setdefault(
        "image_extensions",
        getattr(settings, "diagram_extraction_image_extensions", None) or DEFAULT_IMAGE_EXTENSIONS,
    )
    return cfg


def is_enabled(settings) -> bool:
    """Return true when diagram extraction is explicitly enabled."""
    return bool(get_diagram_config(settings).get("enabled"))


def image_extensions(config: Dict[str, Any]) -> Set[str]:
    """Normalized (lower-case, dot-prefixed) image extensions from config."""
    exts = config.get("image_extensions") or DEFAULT_IMAGE_EXTENSIONS
    return {e.lower() if e.startswith(".") else f".{e.lower()}" for e in exts}


def is_image_path(file_path, config: Dict[str, Any]) -> bool:
    """Return true when file_path is a standalone image handled by vision."""
    return Path(str(file_path)).suffix.lower() in image_extensions(config)


def is_pdf_path(file_path) -> bool:
    """Return true when file_path is a PDF."""
    return Path(str(file_path)).suffix.lower() == ".pdf"
