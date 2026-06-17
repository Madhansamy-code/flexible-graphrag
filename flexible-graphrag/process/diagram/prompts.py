"""Prompt templates for diagram extraction."""

from __future__ import annotations

from typing import Dict


def diagram_prompt(config: Dict, tile_id: str = "whole_page") -> str:
    """Build the structured-output prompt for one image."""
    entity_types = ", ".join(config.get("entity_types", []))
    relation_types = ", ".join(config.get("relation_types", []))
    return (
        "Extract network or engineering diagram assets and links from this image. "
        f"Tile id: {tile_id}. Entity types: {entity_types}. "
        f"Relation types: {relation_types}. Return only JSON with keys "
        "entities and relations. Entity fields: id, name, type, confidence, bbox. "
        "Relation fields: source, target, type, confidence. Use source/target ids."
    )
