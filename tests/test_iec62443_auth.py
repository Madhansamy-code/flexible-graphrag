from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from llama_index.core.graph_stores.types import EntityNode, KG_NODES_KEY, KG_RELATIONS_KEY, Relation
from llama_index.core import Document
from llama_index.core.schema import TextNode

from auth import AuthManager, LoginRequest
from evidence_hub import AgenticNormaliser, ConflictGovernance, FluidSemanticLayer, IBRADeliverableGenerator
from evidence_hub.conversation import EvidenceHubConversation
from evidence_hub.profiles import ProfileRegistry
from ingest.manager import IngestionManager
from process.kg_extractor import count_extracted_entities_and_relations
from rdf.ontology_manager import OntologyManager


def test_iec62443_reference_ontology_loads_expected_anchor_terms():
    manager = OntologyManager()
    ontology_path = Path(__file__).resolve().parents[1] / "schemas" / "iec62443_reference_ontology.ttl"

    manager.load_ontology(str(ontology_path))

    for term in ("FR1", "FR2", "FR3", "FR4", "FR5", "FR6", "FR7"):
        assert term in manager.entities

    for term in ("CSMSPOLICY", "RISKMANAGEMENT", "ASSETMANAGEMENT"):
        assert term in manager.entities

    for term in ("ASSETOWNER", "OPERATORMAINTAINER", "INTEGRATOR", "PRODUCTSUPPLIER"):
        assert term in manager.entities

    for term in ("ZONE", "CONDUIT", "THREATSCENARIO", "SECURITYLEVEL", "RISKASSESSMENT"):
        assert term in manager.entities


def test_auth_manager_rejects_anonymous_mutation_and_accepts_local_user():
    settings = SimpleNamespace(
        auth_enabled=True,
        auth_allow_local_login=True,
        auth_allow_trusted_headers=True,
        auth_users_json=None,
    )
    manager = AuthManager(settings)
    app = FastAPI()

    @app.post("/mutate")
    async def mutate(user=Depends(manager.require_user)):
        return {"user_id": user.user_id, "role": user.role}

    client = TestClient(app)

    assert client.post("/mutate").status_code == 401

    response = client.post(
        "/mutate",
        headers={"X-FGR-User-Id": "analyst1", "X-FGR-User-Role": "reviewer"},
    )
    assert response.status_code == 200
    assert response.json() == {"user_id": "analyst1", "role": "reviewer"}

    logged_in = manager.login(LoginRequest(user_id="sme1", role="sme_contributor"))
    assert logged_in.user_id == "sme1"
    assert logged_in.role == "sme_contributor"


def test_auth_manager_validates_configured_bearer_users():
    settings = SimpleNamespace(
        auth_enabled=True,
        auth_allow_local_login=False,
        auth_allow_trusted_headers=False,
        auth_users_json='[{"token":"unit-token","user_id":"reviewer1","role":"reviewer"}]',
    )
    manager = AuthManager(settings)

    user = manager.require_user(authorization="Bearer unit-token")

    assert user.user_id == "reviewer1"
    assert user.role == "reviewer"

    with pytest.raises(HTTPException):
        manager.require_user(authorization="Bearer wrong-token")


def test_submission_metadata_is_available_on_ingested_documents():
    document = Document(text="example")
    IngestionManager._apply_submission_metadata(
        [document],
        {
            "submitted_by": "analyst1",
            "submitted_by_role": "analyst",
            "submitted_at": "2026-06-18T00:00:00",
            "received_at": "2026-06-18T00:00:00",
        },
        source_type="upload",
    )

    assert document.metadata["submitted_by"] == "analyst1"
    assert document.metadata["submitted_by_role"] == "analyst"
    assert document.metadata["source"] == "upload"
    assert document.metadata["received_at"] == "2026-06-18T00:00:00"
    assert document.metadata["origin_ref"] == "upload"


def test_evidence_hub_semantic_ontology_loads_project_terms():
    manager = OntologyManager()
    ontology_path = Path(__file__).resolve().parents[1] / "schemas" / "evidence_hub_semantic_ontology.ttl"

    manager.load_ontology(str(ontology_path))

    for term in ("EVIDENCE", "ASSET", "ZONE", "CONDUIT", "RISK", "SEMANTICASSERTION"):
        assert term in manager.entities
    for relation in ("RELATESTOFR", "CONCERNSASSET", "SUPPORTEDBYEVIDENCE"):
        assert relation in manager.relations


def test_fluid_semantic_layer_tolerates_partial_and_customer_specific_structure():
    layer = FluidSemanticLayer()
    evidence = layer.propose_node(
        "EVD-1",
        "Evidence",
        source="upload",
        submitted_by="sme1",
        properties={"customer_field": "ECT signalling pack"},
        confidence=0.84,
        citation="page 3",
    )
    layer.propose_node(
        "CAB-7",
        "CustomerCabinetGroup",
        source="upload",
        submitted_by="sme1",
        properties={"local_name": "wayside-cabinet"},
    )
    layer.propose_edge(
        "edge-1",
        evidence.node_id,
        "FR5",
        "relates_to_fr",
        source="upload",
        submitted_by="sme1",
        confidence=0.82,
    )
    layer.accept("edge-1", confirmed_by="reviewer1")

    coverage = layer.query_fr_coverage("fr5")
    assert coverage["evidence"][0].node_id == "EVD-1"
    assert layer.nodes["CAB-7"].node_type == "CustomerCabinetGroup"
    assert layer.edges["edge-1"].provenance["accepted"] is True
    assert layer.query_provenance(submitted_by="sme1")


def test_kg_extractor_propagates_provenance_to_entities_and_relations():
    entity = EntityNode(name="EVD-1", label="Evidence")
    relation = Relation(label="relates_to_fr", source_id="EVD-1", target_id="FR5")
    node = TextNode(
        text="evidence text",
        metadata={
            KG_NODES_KEY: [entity],
            KG_RELATIONS_KEY: [relation],
            "source": "upload",
            "submitted_by": "analyst1",
            "received_at": "2026-06-18T00:00:00",
            "origin_ref": "sample.pdf#page=1",
            "confidence": 0.9,
            "citation": "page 1",
        },
    )

    count_extracted_entities_and_relations([node])

    assert entity.properties["submitted_by"] == "analyst1"
    assert entity.properties["origin_ref"] == "sample.pdf#page=1"
    assert relation.properties["source"] == "upload"
    assert relation.properties["citation"] == "page 1"


def test_ibra_profile_does_not_force_sr_re_or_slt():
    registry = ProfileRegistry()
    profile = registry.default()

    assert profile.profile_id == "ibra_interim"
    assert profile.forced_controls == []
    assert profile.forced_security_levels == []
    assert "Risk" in profile.required_entities


def test_conversation_answers_fr_gap_and_stage_summary():
    layer = FluidSemanticLayer()
    profile = ProfileRegistry().default()
    conversation = EvidenceHubConversation(layer)

    gap = conversation.answer("what gaps remain?", stage="gap", profile=profile, user_id="analyst1")
    assert gap["intent"] == "gap_summary"
    assert "FR5" in gap["gaps"]

    layer.propose_node("EVD-1", "Evidence", source="upload", submitted_by="analyst1")
    layer.propose_edge("edge-1", "EVD-1", "FR5", "relates_to_fr", source="upload", submitted_by="analyst1")
    fr_answer = conversation.answer("show FR5 evidence", stage="qa", profile=profile)
    assert fr_answer["intent"] == "fr_coverage"
    assert fr_answer["coverage"]["evidence"][0].node_id == "EVD-1"


def test_agentic_normaliser_stages_any_text_with_review_packet():
    layer = FluidSemanticLayer()
    profile = ProfileRegistry().default()
    normaliser = AgenticNormaliser(layer)

    result = normaliser.normalise(
        "Asset SIG-PLC-1 in Zone Signalling supports FR5. Risk R-07 notes weak segmentation.",
        source="upload",
        submitted_by="analyst1",
        submitted_by_role="analyst",
        origin_ref="sig.pdf#page=4",
        profile=profile,
        use_llm=False,
    )

    assert result.evidence_id.startswith("EVD-AI-")
    assert any(node.node_type == "Asset" for node in result.nodes)
    assert any(node.node_type == "Risk" for node in result.nodes)
    assert result.auto_accepted == [result.evidence_id]
    assert any(edge.edge_type == "relates_to_fr" for edge in result.edges)
    assert result.review_packet()["at_a_glance"]["review_required_count"] >= 1
    assert layer.nodes[result.evidence_id].provenance["accepted"] is True


def test_agentic_review_acceptance_crystallises_fr_mapping():
    layer = FluidSemanticLayer()
    profile = ProfileRegistry().default()
    result = AgenticNormaliser(layer).normalise(
        "The firewall evidence maps to FR5 for restricted data flow.",
        source="upload",
        submitted_by="analyst1",
        origin_ref="network.pdf#page=2",
        profile=profile,
        use_llm=False,
    )

    fr_edge_id = next(item_id for item_id in result.review_required if item_id.endswith(":relates_to_fr:FR5"))
    layer.accept(fr_edge_id, confirmed_by="reviewer1")

    coverage = layer.query_fr_coverage("FR5")
    assert coverage["evidence"][0].node_id == result.evidence_id
    assert layer.edges[fr_edge_id].provenance["confirmed_by"] == "reviewer1"


def test_governance_fills_blank_fields_without_overwrite():
    layer = FluidSemanticLayer()
    governance = ConflictGovernance(layer)

    layer.propose_node("asset:plc1", "Asset", source="manual", submitted_by="analyst1", properties={"name": ""})
    layer.accept("asset:plc1", confirmed_by="reviewer1")
    proposed = layer.propose_node(
        "asset:plc1",
        "Asset",
        source="upload",
        submitted_by="agent1",
        properties={"name": "PLC-1"},
        confidence=0.91,
        citation="page 2",
    )
    packet = governance.review([proposed.node_id])

    assert packet["at_a_glance"]["blank_fills"] == 1
    assert layer.nodes["asset:plc1"].properties["name"] == "PLC-1"
    assert proposed.node_id != "asset:plc1"


def test_governance_merges_same_values_and_flags_conflicts():
    layer = FluidSemanticLayer()
    governance = ConflictGovernance(layer)

    layer.propose_node("asset:fw1", "Asset", source="manual", submitted_by="analyst1", properties={"name": "Firewall"})
    layer.accept("asset:fw1", confirmed_by="reviewer1")
    same = layer.propose_node("asset:fw1", "Asset", source="upload", submitted_by="agent1", properties={"name": "Firewall"})
    conflict = layer.propose_node("asset:fw1", "Asset", source="upload", submitted_by="agent1", properties={"name": "Core Switch"})

    packet = governance.review([same.node_id, conflict.node_id])

    assert packet["at_a_glance"]["merged"] == 1
    assert packet["at_a_glance"]["needs_review"] == 1
    conflict_decision = [item for item in packet["decisions"] if item["item_id"] == conflict.node_id][0]
    assert conflict_decision["action"] == "review_conflict"
    assert layer.nodes["asset:fw1"].properties["name"] == "Firewall"


def test_governance_resolve_stamps_reviewer_decision():
    layer = FluidSemanticLayer()
    governance = ConflictGovernance(layer)
    item = layer.propose_node("zone:depot", "Zone", source="upload", submitted_by="agent1")

    resolved = governance.resolve(item.node_id, action="not_assessed", reviewer="reviewer1")

    assert resolved.provenance["semantic_state"] == "not_assessed"
    assert resolved.provenance["confirmed_by"] == "reviewer1"


def test_deliverable_generator_emits_five_ibra_artifacts_with_evidence_refs():
    layer = FluidSemanticLayer()
    profile = ProfileRegistry().default()
    layer.propose_node("EVD-1", "Evidence", source="upload", submitted_by="analyst1", properties={"summary": "Firewall rules"})
    layer.propose_node(
        "R-07",
        "Risk",
        source="agentic",
        submitted_by="analyst1",
        properties={"summary": "Weak segmentation", "residual_risk": "major", "treatment": "Tighten conduit policy"},
        confidence=0.87,
    )
    layer.propose_node("zone:signalling", "Zone", source="agentic", submitted_by="analyst1", properties={"name": "Signalling"})
    layer.propose_edge("risk-evidence", "R-07", "EVD-1", "supported_by_evidence", source="agentic", submitted_by="analyst1")
    layer.propose_edge("risk-fr5", "R-07", "FR5", "relates_to_fr", source="agentic", submitted_by="analyst1")
    layer.propose_edge("risk-zone", "R-07", "zone:signalling", "risk_affects_zone", source="agentic", submitted_by="analyst1")

    payload = IBRADeliverableGenerator(layer).generate(profile)

    assert len(payload["artifacts"]) == 5
    risk_register = payload["artifacts"][0]
    assert risk_register["entries"][0]["risk_id"] == "R-07"
    assert risk_register["entries"][0]["evidence_refs"][0]["evidence_id"] == "EVD-1"
    assert "FR5" in risk_register["entries"][0]["frs"]
    assert any("non-intrusive" in caveat for caveat in risk_register["caveats"])


def test_deliverable_generator_marks_fr_gaps_in_roadmap():
    layer = FluidSemanticLayer()
    profile = ProfileRegistry().default()
    layer.propose_node("EVD-5", "Evidence", source="upload", submitted_by="analyst1")
    layer.propose_edge("evd-fr5", "EVD-5", "FR5", "relates_to_fr", source="upload", submitted_by="analyst1")

    artifacts = IBRADeliverableGenerator(layer).generate(profile)["artifacts"]
    roadmap = [item for item in artifacts if item["artifact_id"] == "roadmap_to_full_iec62443"][0]

    statuses = {entry["fr"]: entry["status"] for entry in roadmap["entries"]}
    assert statuses["FR5"] == "candidate_supported"
    assert statuses["FR1"] == "gap"
