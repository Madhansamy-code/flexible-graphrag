"""Inject diagram triples into LlamaIndex node metadata."""

from __future__ import annotations

from typing import Iterable, Tuple

from .models import DiagramExtractionResult


DIAGRAM_METADATA_KEY = "diagram_extraction"
DIAGRAM_DIRECT_KG_KEY = "diagram_direct_kg_only"
DIAGRAM_CONFIDENCE_KEY = "diagram_confidence"


def inject_diagram_triples(nodes: Iterable, confidence_property: str = "confidence") -> Tuple[int, int]:
    """Attach EntityNode/Relation objects for nodes with diagram metadata."""
    total_entities = total_relations = 0
    for node in nodes:
        payload = (getattr(node, "metadata", None) or {}).get(DIAGRAM_METADATA_KEY)
        if not payload:
            continue
        entities, relations, confidence = _to_kg_objects(payload, confidence_property)
        _append_kg(node, entities, relations, confidence)
        total_entities += len(entities)
        total_relations += len(relations)
    return total_entities, total_relations


def result_passes_confidence(metadata: dict, min_confidence) -> bool:
    """Return true when a retrieved result passes diagram confidence filtering."""
    if min_confidence is None or DIAGRAM_CONFIDENCE_KEY not in metadata:
        return True
    return float(metadata.get(DIAGRAM_CONFIDENCE_KEY) or 0.0) >= float(min_confidence)


def _to_kg_objects(payload, confidence_property: str):
    from llama_index.core.graph_stores.types import EntityNode, Relation

    result = DiagramExtractionResult.model_validate(payload)
    entities = [_make_entity(EntityNode, item, confidence_property, result) for item in result.entities]
    relations = [_make_relation(Relation, item, confidence_property, result) for item in result.relations]
    return entities, relations, result.confidence


def _make_entity(cls, item, confidence_property: str, result):
    props = dict(item.properties)
    props.update({confidence_property: item.confidence, "source_tile": item.source_tile, "bbox": item.bbox})
    props.update({"source_page": result.page_number, "source_file": result.source_file})
    try:
        return cls(name=item.name, label=item.type, properties=props)
    except TypeError:
        entity = cls(name=item.name, label=item.type)
        entity.properties = props
        return entity


def _make_relation(cls, item, confidence_property: str, result):
    props = dict(item.properties)
    props.update({confidence_property: item.confidence, "source_tile": item.source_tile})
    props.update({"source_page": result.page_number, "source_file": result.source_file})
    try:
        return cls(label=item.type, source_id=item.source, target_id=item.target, properties=props)
    except TypeError:
        rel = cls(label=item.type, source_id=item.source, target_id=item.target)
        rel.properties = props
        return rel


def _append_kg(node, entities, relations, confidence: float) -> None:
    from llama_index.core.graph_stores.types import KG_NODES_KEY, KG_RELATIONS_KEY

    metadata = node.metadata
    metadata.setdefault(KG_NODES_KEY, []).extend(entities)
    metadata.setdefault(KG_RELATIONS_KEY, []).extend(relations)
    metadata[DIAGRAM_DIRECT_KG_KEY] = True
    metadata[DIAGRAM_CONFIDENCE_KEY] = confidence
