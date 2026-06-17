"""Diagram-aware PDF extraction helpers."""

from .enrichment import enrich_documents_with_diagrams
from .injection import inject_diagram_triples

__all__ = ["enrich_documents_with_diagrams", "inject_diagram_triples"]
