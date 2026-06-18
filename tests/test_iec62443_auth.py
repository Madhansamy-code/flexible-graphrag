from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from llama_index.core.graph_stores.types import EntityNode, KG_NODES_KEY, KG_RELATIONS_KEY, Relation
from llama_index.core import Document
from llama_index.core.schema import TextNode

from auth import AuthManager, LoginRequest
from evidence_hub import (
    AgentRun,
    AgentStep,
    AgenticEvidenceRuntime,
    AgenticNormaliser,
    AssertionState,
    ConflictGovernance,
    EvidenceAssertion,
    EvidenceSourceEvent,
    FluidSemanticLayer,
    IBRADeliverableGenerator,
    JsonFileEvidenceRepository,
    ReviewItem,
    ReviewPacket,
    ReviewState,
    RunState,
    SourceExcerpt,
    StepState,
)
from evidence_hub.conversation import EvidenceHubConversation
from evidence_hub.api import build_runtime_router
from evidence_hub.ingest_hook import ingest_request_content, run_agentic_ingest_hook
from evidence_hub.profiles import ProfileRegistry
from evidence_hub.security import redacted_ingest_payload, require_review_decision_role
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


def test_evidence_review_routes_require_reviewer_and_prevent_spoofing():
    settings = SimpleNamespace(
        auth_enabled=True,
        auth_allow_local_login=True,
        auth_allow_trusted_headers=True,
        auth_users_json=None,
    )
    manager = AuthManager(settings)
    layer = FluidSemanticLayer()
    layer.propose_node("EVD-SEC-1", "Evidence", source="upload", submitted_by="analyst1")
    app = FastAPI()

    @app.post("/accept/{item_id}")
    async def accept(item_id: str, body: dict, user=Depends(manager.require_user)):
        require_review_decision_role(user)
        item = layer.accept(item_id, confirmed_by=user.user_id)
        return {"confirmed_by": item.provenance["confirmed_by"]}

    @app.get("/provenance")
    async def provenance(user=Depends(manager.require_user)):
        return {"items": [item.node_id for item in layer.query_provenance()]}

    client = TestClient(app)

    assert client.get("/provenance").status_code == 401
    analyst = client.post(
        "/accept/EVD-SEC-1",
        json={"confirmed_by": "spoofed-admin"},
        headers={"X-FGR-User-Id": "analyst1", "X-FGR-User-Role": "analyst"},
    )
    assert analyst.status_code == 403

    reviewer = client.post(
        "/accept/EVD-SEC-1",
        json={"confirmed_by": "spoofed-admin"},
        headers={"X-FGR-User-Id": "reviewer1", "X-FGR-User-Role": "reviewer"},
    )
    assert reviewer.status_code == 200
    assert reviewer.json()["confirmed_by"] == "reviewer1"


def test_redacted_ingest_payload_masks_secret_fields():
    request = SimpleNamespace(
        dict=lambda: {
            "data_source": "s3",
            "s3_config": {
                "bucket_name": "evidence",
                "aws_access_key_id": "value",
                "aws_secret_access_key": "value",
            },
            "box_config": {"developer_token": "value", "folder_id": "0"},
        }
    )

    payload = redacted_ingest_payload(request)

    assert payload["s3_config"]["bucket_name"] == "evidence"
    assert payload["s3_config"]["aws_access_key_id"] == "[REDACTED]"
    assert payload["s3_config"]["aws_secret_access_key"] == "[REDACTED]"
    assert payload["box_config"]["developer_token"] == "[REDACTED]"
    assert payload["box_config"]["folder_id"] == "0"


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


def test_agentic_runtime_repository_round_trips_across_reload(tmp_path):
    repository_path = tmp_path / "runtime-state.json"
    repository = JsonFileEvidenceRepository(repository_path)
    event = EvidenceSourceEvent(
        event_id="event-1",
        project_id="ibra",
        source="upload",
        origin_ref="sig.pdf#page=4",
        submitted_by="analyst1",
        content="Asset SIG-PLC-1 supports FR5.",
        content_hash="hash-content",
    )
    excerpt = SourceExcerpt(
        excerpt_id="excerpt-1",
        project_id="ibra",
        source="upload",
        origin_ref=event.origin_ref,
        text="SIG-PLC-1 supports FR5",
        snippet_hash="hash-snippet",
        source_event_id=event.event_id,
    )
    assertion = EvidenceAssertion(
        assertion_id="assertion-1",
        project_id="ibra",
        assertion_type="edge",
        subject_id="SIG-PLC-1",
        predicate="relates_to_fr",
        object_id="FR5",
        state=AssertionState.ACCEPTED,
        source_event_id=event.event_id,
        excerpt_ids=[excerpt.excerpt_id],
        provenance_ids=["provenance-1"],
        confirmed_by="reviewer1",
    )
    run = AgentRun(
        run_id="run-1",
        project_id="ibra",
        source_event_id=event.event_id,
        state=RunState.WAITING_REVIEW,
    )
    step = AgentStep(
        step_id="step-1",
        run_id=run.run_id,
        name="source_verifier",
        state=StepState.COMPLETED,
        input_ids=[event.event_id],
        output_ids=[assertion.assertion_id],
    )
    review = ReviewItem(
        review_item_id="review-1",
        project_id="ibra",
        assertion_ids=[assertion.assertion_id],
        excerpt_ids=[excerpt.excerpt_id],
        summary="FR5 mapping needs reviewer confirmation.",
    )
    packet = ReviewPacket(
        packet_id="packet-1",
        project_id="ibra",
        run_id=run.run_id,
        item_ids=[review.review_item_id],
        at_a_glance={"open": 1},
    )

    repository.save_source_event(event)
    repository.save_excerpt(excerpt)
    repository.save_assertion(assertion)
    repository.save_run(run)
    repository.save_step(step)
    repository.save_review_item(review)
    repository.save_review_packet(packet)

    reloaded = JsonFileEvidenceRepository(repository_path)
    assert reloaded.get_source_event(event.event_id).origin_ref == "sig.pdf#page=4"
    assert reloaded.get_excerpt(excerpt.excerpt_id).source_event_id == event.event_id
    assert reloaded.get_assertion(assertion.assertion_id).state == AssertionState.ACCEPTED
    assert reloaded.get_assertion(assertion.assertion_id).has_required_provenance()
    assert reloaded.get_run(run.run_id).state == RunState.WAITING_REVIEW
    assert reloaded.list_steps(run_id=run.run_id)[0].state == StepState.COMPLETED
    assert reloaded.get_review_packet(packet.packet_id).item_ids == [review.review_item_id]


def test_fluid_semantic_layer_can_mirror_accepted_assertions_to_repository(tmp_path):
    repository = JsonFileEvidenceRepository(tmp_path / "runtime-state.json")
    layer = FluidSemanticLayer(repository=repository, project_id="ibra")

    layer.propose_node(
        "EVD-1",
        "Evidence",
        source="upload",
        submitted_by="analyst1",
        origin_ref="sig.pdf#page=4",
        citation="SIG-PLC-1 supports FR5",
    )
    layer.accept("EVD-1", confirmed_by="reviewer1")

    reloaded = JsonFileEvidenceRepository(tmp_path / "runtime-state.json")
    assertion = reloaded.get_assertion("node:EVD-1")
    assert assertion.state == AssertionState.ACCEPTED
    assert assertion.confirmed_by == "reviewer1"
    assert assertion.has_required_provenance()
    assert reloaded.get_source_event(assertion.source_event_id).submitted_by == "analyst1"
    assert reloaded.get_excerpt(assertion.excerpt_ids[0]).text == "SIG-PLC-1 supports FR5"


def test_agentic_evidence_runtime_persists_state_machine_and_review_packet(tmp_path):
    repository = JsonFileEvidenceRepository(tmp_path / "runtime-state.json")
    runtime = AgenticEvidenceRuntime(repository)
    event = EvidenceSourceEvent(
        event_id="event-runtime-1",
        project_id="ibra",
        source="upload",
        origin_ref="sig.pdf#page=4",
        submitted_by="analyst1",
        content="Asset SIG-PLC-1 supports FR5. Risk R-07 notes weak segmentation.",
        content_hash="hash-content",
    )

    run = runtime.start(event)

    reloaded = JsonFileEvidenceRepository(tmp_path / "runtime-state.json")
    stored_run = reloaded.get_run(run.run_id)
    packet = reloaded.get_review_packet(stored_run.review_packet_id)
    assertions = reloaded.list_assertions(project_id="ibra")
    fr_assertions = [item for item in assertions if item.predicate == "relates_to_fr"]
    accepted_assets = [item for item in assertions if item.predicate == "Asset"]

    assert stored_run.run_id == "run:event-runtime-1"
    assert stored_run.state == RunState.WAITING_REVIEW
    assert stored_run.step_ids == [
        "run:event-runtime-1:classifier",
        "run:event-runtime-1:extractor",
        "run:event-runtime-1:source_verifier",
        "run:event-runtime-1:governor",
        "run:event-runtime-1:review_packager",
    ]
    assert all(reloaded.get_step(step_id).state == StepState.COMPLETED for step_id in stored_run.step_ids)
    assert packet.at_a_glance["review_required_count"] >= 2
    assert fr_assertions[0].state == AssertionState.NEEDS_REVIEW
    assert accepted_assets[0].state == AssertionState.ACCEPTED
    assert accepted_assets[0].has_required_provenance()
    assert reloaded.get_review_item(packet.item_ids[0]).state == ReviewState.OPEN


def test_agentic_runtime_llm_adapter_valid_invalid_and_error_paths(tmp_path):
    valid_payload = '{"frs":["FR5"],"assets":[{"id":"asset:fw1","name":"FW1"}],"risks":[]}'
    cases = [
        (_FakeLLM(valid_payload), None, True),
        (_FakeLLM("not json"), "llm_invalid_json", False),
        (_FailingLLM(), "llm_error:RuntimeError", False),
    ]

    for index, (llm, expected_error, expects_llm_asset) in enumerate(cases):
        repository = JsonFileEvidenceRepository(tmp_path / f"runtime-{index}.json")
        runtime = AgenticEvidenceRuntime(repository, llm=llm)
        event = EvidenceSourceEvent(
            event_id=f"event-llm-{index}",
            project_id="ibra",
            source="upload",
            origin_ref=f"llm.pdf#page={index}",
            submitted_by="analyst1",
            content="Asset PLC-1 supports FR5.",
            content_hash=f"hash-{index}",
        )

        run = runtime.start(event)
        assertions = repository.list_assertions(project_id="ibra")
        asset_ids = {item.subject_id for item in assertions if item.predicate == "Asset"}

        assert run.error == expected_error
        assert ("asset:fw1" in asset_ids) is expects_llm_asset
        assert any(item.predicate == "relates_to_fr" for item in assertions)


def test_agentic_runtime_review_api_contracts(tmp_path):
    settings = SimpleNamespace(
        auth_enabled=True,
        auth_allow_local_login=True,
        auth_allow_trusted_headers=True,
        auth_users_json=None,
    )
    manager = AuthManager(settings)
    repository = JsonFileEvidenceRepository(tmp_path / "runtime-api.json")
    runtime = AgenticEvidenceRuntime(repository)
    event = EvidenceSourceEvent(
        event_id="event-api-1",
        project_id="ibra",
        source="upload",
        origin_ref="api.pdf#page=1",
        submitted_by="analyst1",
        content="Asset PLC-1 supports FR5.",
        content_hash="hash-api",
    )
    run = runtime.start(event)
    packet = repository.get_review_packet(run.review_packet_id)
    review_item_id = packet.item_ids[0]
    excerpt_id = repository.get_review_item(review_item_id).excerpt_ids[0]
    app = FastAPI()
    app.include_router(build_runtime_router(repository, manager), prefix="/api/evidence-hub")
    client = TestClient(app)

    assert client.get("/api/evidence-hub/runtime/review-queue").status_code == 401
    analyst_headers = {"X-FGR-User-Id": "analyst1", "X-FGR-User-Role": "analyst"}
    reviewer_headers = {"X-FGR-User-Id": "reviewer1", "X-FGR-User-Role": "reviewer"}

    runs = client.get("/api/evidence-hub/runtime/runs", headers=analyst_headers)
    detail = client.get(f"/api/evidence-hub/runtime/runs/{run.run_id}", headers=analyst_headers)
    queue = client.get("/api/evidence-hub/runtime/review-queue", headers=analyst_headers)
    item = client.get(f"/api/evidence-hub/runtime/review-items/{review_item_id}", headers=analyst_headers)
    excerpt = client.get(f"/api/evidence-hub/runtime/source-excerpts/{excerpt_id}", headers=analyst_headers)

    assert runs.status_code == 200
    assert detail.json()["run"]["review_packet_id"] == packet.packet_id
    assert queue.json()["at_a_glance"]["open_count"] == 1
    assert item.json()["review_item"]["assertions"][0]["predicate"] == "relates_to_fr"
    assert excerpt.json()["source_excerpt"]["origin_ref"] == "api.pdf#page=1"
    assert client.get("/api/evidence-hub/runtime/review-items/missing", headers=analyst_headers).status_code == 404

    analyst_resolve = client.post(
        f"/api/evidence-hub/runtime/review-items/{review_item_id}/resolve",
        json={"action": "accept"},
        headers=analyst_headers,
    )
    bad_action = client.post(
        f"/api/evidence-hub/runtime/review-items/{review_item_id}/resolve",
        json={"action": "bogus"},
        headers=reviewer_headers,
    )
    reviewer_resolve = client.post(
        f"/api/evidence-hub/runtime/review-items/{review_item_id}/resolve",
        json={"action": "accept", "reason": "source excerpt checked"},
        headers=reviewer_headers,
    )

    assert analyst_resolve.status_code == 403
    assert bad_action.status_code == 422
    assert reviewer_resolve.status_code == 200
    assert reviewer_resolve.json()["review_item"]["resolved_by"] == "reviewer1"
    assert repository.get_assertion(item.json()["review_item"]["assertion_ids"][0]).state == AssertionState.ACCEPTED


def test_agentic_ingest_hook_is_dark_launch_and_preserves_contract(tmp_path):
    repository = JsonFileEvidenceRepository(tmp_path / "runtime-hook.json")
    runtime = AgenticEvidenceRuntime(repository)

    disabled = run_agentic_ingest_hook(
        runtime,
        content="Asset PLC-1 supports FR5.",
        source="ingest:text",
        origin_ref="fixture.txt",
        submitted_by="analyst1",
        submitted_by_role="analyst",
        processing_id="proc-1",
        enabled=False,
    )

    assert disabled is None
    assert repository.list_runs() == []

    enabled = run_agentic_ingest_hook(
        runtime,
        content="Asset PLC-1 supports FR5.",
        source="ingest:text",
        origin_ref="fixture.txt",
        submitted_by="analyst1",
        submitted_by_role="analyst",
        processing_id="proc-1",
        enabled=True,
    )

    assert enabled["enabled"] is True
    assert enabled["run_id"].startswith("run:ingest:proc-1")
    assert enabled["at_a_glance"]["review_required_count"] == 1
    assert repository.get_run(enabled["run_id"]).review_packet_id == enabled["review_packet_id"]
    assert repository.list_review_items(project_id="default")


def test_ingest_request_content_summarises_file_sources_without_secrets():
    content = ingest_request_content("filesystem", ["/tmp/a.pdf", "/tmp/b.pdf"])

    assert "filesystem" in content
    assert "/tmp/a.pdf" in content
    assert "/tmp/b.pdf" in content


class _FakeLLM:
    def __init__(self, content):
        self.content = content

    def invoke(self, prompt):
        return self.content


class _FailingLLM:
    def invoke(self, prompt):
        raise RuntimeError("boom")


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
