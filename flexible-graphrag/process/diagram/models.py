"""Typed models for diagram extraction."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


PageType = Literal["TEXT", "TABLE", "DIAGRAM", "IMAGE_ONLY", "MIXED"]


class PageClassification(BaseModel):
    page_number: int
    page_type: PageType
    text_chars: int = 0
    text: str = ""
    image_count: int = 0
    confidence: float = 0.0
    reason: str = ""


class TileSpec(BaseModel):
    tile_id: str
    page_number: int
    row: int
    col: int
    bbox: List[float]
    image_bytes: bytes = b""


class DiagramEntity(BaseModel):
    id: str
    name: str
    type: str
    confidence: float = 1.0
    bbox: Optional[List[float]] = None
    source_tile: Optional[str] = None
    properties: Dict[str, Any] = Field(default_factory=dict)


class DiagramRelation(BaseModel):
    source: str
    target: str
    type: str
    confidence: float = 1.0
    source_tile: Optional[str] = None
    properties: Dict[str, Any] = Field(default_factory=dict)


class DiagramExtractionResult(BaseModel):
    page_number: int
    page_type: PageType = "DIAGRAM"
    entities: List[DiagramEntity] = Field(default_factory=list)
    relations: List[DiagramRelation] = Field(default_factory=list)
    confidence: float = 0.0
    source_file: str = ""

    def to_document_text(self) -> str:
        entity_names = ", ".join(e.name for e in self.entities) or "none"
        relation_bits = [f"{r.source} {r.type} {r.target}" for r in self.relations]
        relation_text = "; ".join(relation_bits) or "none"
        return (
            f"Diagram page {self.page_number}: assets: {entity_names}. "
            f"Links: {relation_text}."
        )
