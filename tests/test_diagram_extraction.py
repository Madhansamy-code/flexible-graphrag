import sys
import types

import pytest

from process.diagram.injection import (
    DIAGRAM_CONFIDENCE_KEY,
    DIAGRAM_DIRECT_KG_KEY,
    DIAGRAM_DUPLICATE_KEY,
    DIAGRAM_METADATA_KEY,
    inject_diagram_triples,
    result_passes_confidence,
)
from process.diagram.models import DiagramEntity, DiagramExtractionResult, DiagramRelation
from process.diagram.page_classifier import _classify_page
from process.diagram.reconcile import reconcile_results

pytestmark = pytest.mark.diagram


class _Node:
    def __init__(self, metadata):
        self.metadata = metadata


def _install_fake_llamaindex(monkeypatch):
    module = types.ModuleType("llama_index.core.graph_stores.types")

    class EntityNode:
        def __init__(self, name, label, properties=None):
            self.name = name
            self.label = label
            self.properties = properties or {}

    class Relation:
        def __init__(self, label, source_id, target_id, properties=None):
            self.label = label
            self.source_id = source_id
            self.target_id = target_id
            self.properties = properties or {}

    module.EntityNode = EntityNode
    module.Relation = Relation
    module.KG_NODES_KEY = "nodes"
    module.KG_RELATIONS_KEY = "relations"
    monkeypatch.setitem(sys.modules, "llama_index.core.graph_stores.types", module)


def test_reconcile_scores_and_tags_confidence():
    result = DiagramExtractionResult(
        page_number=2,
        entities=[DiagramEntity(id="sw1", name="SW1", type="NetworkSwitch", confidence=0.5)],
        relations=[DiagramRelation(source="sw1", target="core", type="connects_to", confidence=0.6)],
    )

    merged = reconcile_results(
        [result],
        {
            "confidence_threshold": 0.65,
            "entity_types": ["NetworkSwitch"],
            "relation_types": ["connects_to"],
        },
        page_text="SW1 connects to core",
    )

    assert merged.entities[0].properties["confidence_tag"] == "accepted"
    assert merged.relations[0].properties["confidence_tag"] == "accepted"


def test_inject_diagram_triples_uses_llamaindex_metadata_keys(monkeypatch):
    _install_fake_llamaindex(monkeypatch)
    payload = DiagramExtractionResult(
        page_number=4,
        source_file="network.pdf",
        confidence=0.7,
        entities=[
            DiagramEntity(id="sw1", name="SW1", type="NetworkSwitch", confidence=0.9),
            DiagramEntity(id="core", name="CORE", type="CoreSwitch", confidence=0.85),
        ],
        relations=[DiagramRelation(source="sw1", target="core", type="uplinks_to", confidence=0.8)],
    ).model_dump()
    node = _Node({DIAGRAM_METADATA_KEY: payload})

    entity_count, relation_count = inject_diagram_triples([node])

    assert (entity_count, relation_count) == (2, 1)
    assert node.metadata[DIAGRAM_DIRECT_KG_KEY] is True
    assert node.metadata[DIAGRAM_CONFIDENCE_KEY] == 0.7
    assert node.metadata["nodes"][0].properties["source_page"] == 4
    assert node.metadata["relations"][0].properties["confidence"] == 0.8
    assert node.metadata["relations"][0].source_id == "SW1"
    assert node.metadata["relations"][0].target_id == "CORE"


def test_result_passes_confidence_only_filters_diagram_metadata():
    assert result_passes_confidence({}, 0.9) is True
    assert result_passes_confidence({DIAGRAM_CONFIDENCE_KEY: 0.95}, 0.9) is True
    assert result_passes_confidence({DIAGRAM_CONFIDENCE_KEY: 0.5}, 0.9) is False


def test_reconcile_does_not_penalize_when_ontology_lists_are_empty():
    result = DiagramExtractionResult(
        page_number=2,
        entities=[DiagramEntity(id="sw1", name="SW1", type="NetworkSwitch", confidence=0.66)],
    )

    merged = reconcile_results([result], {"confidence_threshold": 0.65})

    assert merged.entities[0].properties["confidence_tag"] == "accepted"


def test_reconcile_records_verification_votes():
    low_vote = DiagramExtractionResult(
        page_number=2,
        entities=[DiagramEntity(id="sw1", name="SW1", type="NetworkSwitch", confidence=0.8)],
    )
    confirmed = DiagramExtractionResult(
        page_number=2,
        entities=[DiagramEntity(id="sw1", name="SW1", type="NetworkSwitch", confidence=0.82)],
    )

    merged = reconcile_results(
        [low_vote, confirmed],
        {"confidence_threshold": 0.65, "verification_samples": 3},
    )

    assert merged.entities[0].properties["verification_votes"] == 2
    assert merged.entities[0].properties["verification_required"] == 2
    assert merged.entities[0].properties["verified_by_majority"] is True


def test_inject_diagram_triples_skips_duplicate_payload_chunks(monkeypatch):
    _install_fake_llamaindex(monkeypatch)
    payload = DiagramExtractionResult(
        page_number=4,
        source_file="network.pdf",
        confidence=0.7,
        entities=[DiagramEntity(id="sw1", name="SW1", type="NetworkSwitch", confidence=0.9)],
        relations=[DiagramRelation(source="sw1", target="sw1", type="connects_to", confidence=0.8)],
    ).model_dump()
    nodes = [_Node({DIAGRAM_METADATA_KEY: payload}), _Node({DIAGRAM_METADATA_KEY: payload})]

    entity_count, relation_count = inject_diagram_triples(nodes)

    assert (entity_count, relation_count) == (1, 1)
    assert nodes[0].metadata[DIAGRAM_DIRECT_KG_KEY] is True
    assert nodes[1].metadata[DIAGRAM_DIRECT_KG_KEY] is True
    assert nodes[1].metadata[DIAGRAM_DUPLICATE_KEY] is True
    assert "nodes" not in nodes[1].metadata


def test_classifier_preserves_page_text_for_confidence_cross_check():
    page = _classify_page(1, "SW1 connects to core", 1, {"diagram_text_max_chars": 180})

    assert page.page_type == "DIAGRAM"
    assert page.text == "SW1 connects to core"
