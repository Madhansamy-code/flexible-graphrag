"""Reconcile and score per-tile diagram extractions."""

from __future__ import annotations

import re
from typing import Dict, Iterable, List

from .models import DiagramEntity, DiagramExtractionResult, DiagramRelation


def reconcile_results(
    samples: Iterable[DiagramExtractionResult],
    config: Dict,
    page_text: str = "",
) -> DiagramExtractionResult:
    """Merge page/tile samples into one page graph."""
    samples = list(samples)
    if not samples:
        return DiagramExtractionResult(page_number=0)
    entities = _merge_entities((e for s in samples for e in s.entities), config, page_text)
    id_map = _entity_id_map(entities)
    relations = _merge_relations((r for s in samples for r in s.relations), id_map, config, page_text)
    confidence = _average([e.confidence for e in entities] + [r.confidence for r in relations])
    return DiagramExtractionResult(
        page_number=samples[0].page_number,
        page_type=samples[0].page_type,
        entities=entities,
        relations=relations,
        confidence=confidence,
        source_file=samples[0].source_file,
    )


def _merge_entities(items: Iterable[DiagramEntity], config: Dict, page_text: str) -> List[DiagramEntity]:
    grouped: Dict[str, List[DiagramEntity]] = {}
    for entity in items:
        key = _norm(entity.name or entity.id)
        if not key:
            continue
        entity.confidence = _score_item(entity.confidence, entity.type, entity.name, config, page_text, True)
        grouped.setdefault(key, []).append(entity)
    merged = [_select_with_vote(group, config) for group in grouped.values()]
    return merged


def _merge_relations(
    items: Iterable[DiagramRelation],
    id_map: Dict[str, str],
    config: Dict,
    page_text: str,
) -> List[DiagramRelation]:
    grouped: Dict[tuple, List[DiagramRelation]] = {}
    for rel in items:
        rel.source = id_map.get(_norm(rel.source), rel.source)
        rel.target = id_map.get(_norm(rel.target), rel.target)
        key = (_norm(rel.source), _norm(rel.type), _norm(rel.target))
        if not all(key):
            continue
        rel.confidence = _score_item(rel.confidence, rel.type, rel.type, config, page_text, False)
        grouped.setdefault(key, []).append(rel)
    merged = [_select_with_vote(group, config) for group in grouped.values()]
    return merged


def _entity_id_map(entities: List[DiagramEntity]) -> Dict[str, str]:
    id_map: Dict[str, str] = {}
    for entity in entities:
        for value in (entity.id, entity.name):
            key = _norm(value)
            if key:
                id_map[key] = entity.id
    return id_map


def _select_with_vote(items: List, config: Dict):
    selected = max(items, key=lambda item: item.confidence)
    votes = len(items)
    required = _majority_threshold(config)
    confirmed = votes >= required
    selected.properties["verification_votes"] = votes
    selected.properties["verification_required"] = required
    selected.properties["verified_by_majority"] = confirmed
    if not confirmed:
        selected.confidence = max(0.0, min(selected.confidence * 0.75, 1.0))
    _tag_confidence(selected.properties, selected.confidence, config)
    return selected


def _majority_threshold(config: Dict) -> int:
    samples = max(1, int(config.get("verification_samples", 1)))
    return (samples // 2) + 1 if samples > 1 else 1


def _score_item(base: float, type_name: str, text: str, config: Dict, page_text: str, entity: bool) -> float:
    allowed = config.get("entity_types" if entity else "relation_types", [])
    score = base
    if allowed:
        score += 0.1 if type_name in allowed else -0.1
    if page_text and text and _norm(text) in _norm(page_text):
        score += 0.1
    return max(0.0, min(score, 1.0))


def _average(values: List[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _tag_confidence(properties: dict, confidence: float, config: Dict) -> None:
    threshold = float(config.get("confidence_threshold", 0.65))
    properties["confidence_tag"] = "low" if confidence < threshold else "accepted"


def _norm(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").lower())
