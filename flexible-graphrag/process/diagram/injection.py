"""Inject diagram triples into LlamaIndex node metadata."""

from __future__ import annotations

from typing import Iterable, Tuple

from .models import DiagramExtractionResult


DIAGRAM_METADATA_KEY = "diagram_extraction"
DIAGRAM_DIRECT_KG_KEY = "diagram_direct_kg_only"
DIAGRAM_CONFIDENCE_KEY = "diagram_confidence"
DIAGRAM_DUPLICATE_KEY = "diagram_duplicate_payload"


def inject_diagram_triples(nodes: Iterable, confidence_property: str = "confidence") -> Tuple[int, int]:
    """Attach EntityNode/Relation objects for nodes with diagram metadata."""
    total_entities = total_relations = 0
    seen_payloads = set()
    for node in nodes:
        payload = (getattr(node, "metadata", None) or {}).get(DIAGRAM_METADATA_KEY)
        if not payload:
            continue
        result = DiagramExtractionResult.model_validate(payload)
        if _result_key(result) in seen_payloads:
            _mark_duplicate(node, result.confidence)
            continue
        seen_payloads.add(_result_key(result))
        entities, relations, confidence = _to_kg_objects(result, confidence_property)
        _append_kg(node, entities, relations, confidence)
        total_entities += len(entities)
        total_relations += len(relations)
    return total_entities, total_relations


def result_passes_confidence(metadata: dict, min_confidence) -> bool:
    """Return true when a retrieved result passes diagram confidence filtering."""
    if min_confidence is None or DIAGRAM_CONFIDENCE_KEY not in metadata:
        return True
    return float(metadata.get(DIAGRAM_CONFIDENCE_KEY) or 0.0) >= float(min_confidence)


def _to_kg_objects(result: DiagramExtractionResult, confidence_property: str):
    from llama_index.core.graph_stores.types import EntityNode, Relation

    entities = [_make_entity(EntityNode, item, confidence_property, result) for item in result.entities]
    entity_ids = _entity_node_ids(result)
    relations = [
        _make_relation(Relation, item, confidence_property, result, entity_ids)
        for item in result.relations
    ]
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


def _make_relation(cls, item, confidence_property: str, result, entity_ids: dict):
    props = dict(item.properties)
    props.update({confidence_property: item.confidence, "source_tile": item.source_tile})
    props.update({"source_page": result.page_number, "source_file": result.source_file})
    source_id = entity_ids.get(item.source, item.source)
    target_id = entity_ids.get(item.target, item.target)
    try:
        return cls(label=item.type, source_id=source_id, target_id=target_id, properties=props)
    except TypeError:
        rel = cls(label=item.type, source_id=source_id, target_id=target_id)
        rel.properties = props
        return rel


def _append_kg(node, entities, relations, confidence: float) -> None:
    from llama_index.core.graph_stores.types import KG_NODES_KEY, KG_RELATIONS_KEY

    metadata = node.metadata
    metadata.setdefault(KG_NODES_KEY, []).extend(entities)
    metadata.setdefault(KG_RELATIONS_KEY, []).extend(relations)
    metadata[DIAGRAM_DIRECT_KG_KEY] = True
    metadata[DIAGRAM_CONFIDENCE_KEY] = confidence


def _mark_duplicate(node, confidence: float) -> None:
    metadata = node.metadata
    metadata[DIAGRAM_DIRECT_KG_KEY] = True
    metadata[DIAGRAM_DUPLICATE_KEY] = True
    metadata[DIAGRAM_CONFIDENCE_KEY] = confidence


def _entity_node_ids(result: DiagramExtractionResult) -> dict:
    ids = {}
    for entity in result.entities:
        ids[entity.id] = entity.name
        ids[entity.name] = entity.name
    return ids


def _result_key(result: DiagramExtractionResult) -> tuple:
    return (result.source_file, result.page_number)
