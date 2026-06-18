"""Persistence mirror for semantic-layer assertions."""

from hashlib import sha256
from typing import Any, Optional

from .contracts import AssertionState, EvidenceAssertion, EvidenceSourceEvent, SourceExcerpt
from .persistence import EvidenceRuntimeRepository
from .provenance import utc_now_iso


class SemanticRepositoryMirror:
    def __init__(self, repository: EvidenceRuntimeRepository, project_id: str):
        self.repository = repository
        self.project_id = project_id

    def record_node(self, node: Any) -> None:
        self._record_assertion(
            assertion_id=f"node:{node.node_id}",
            assertion_type="node",
            subject_id=node.node_id,
            predicate=node.node_type,
            item=node,
        )

    def record_edge(self, edge: Any) -> None:
        self._record_assertion(
            assertion_id=f"edge:{edge.edge_id}",
            assertion_type="edge",
            subject_id=edge.source_id,
            predicate=edge.edge_type,
            object_id=edge.target_id,
            item=edge,
        )

    def record_item(self, item: Any) -> None:
        if hasattr(item, "node_id"):
            self.record_node(item)
            return
        self.record_edge(item)

    def record_acceptance(self, item: Any, *, confirmed_by: str) -> None:
        self.record_item(item)
        assertion_id = self._assertion_id(item)
        assertion = self.repository.get_assertion(assertion_id)
        if assertion is None:
            return
        assertion.state = AssertionState.ACCEPTED
        assertion.confirmed_by = confirmed_by
        assertion.updated_at = utc_now_iso()
        self.repository.save_assertion(assertion)

    def _record_assertion(
        self,
        *,
        assertion_id: str,
        assertion_type: str,
        subject_id: str,
        predicate: str,
        item: Any,
        object_id: Optional[str] = None,
    ) -> None:
        event, excerpt = self._record_sources(item)
        assertion = EvidenceAssertion(
            assertion_id=assertion_id,
            project_id=self.project_id,
            assertion_type=assertion_type,
            subject_id=subject_id,
            predicate=predicate,
            object_id=object_id,
            properties=dict(item.properties),
            state=self._assertion_state(item),
            source_event_id=event.event_id,
            excerpt_ids=[excerpt.excerpt_id],
            provenance_ids=[self._provenance_id(item)],
            confidence=item.provenance.get("confidence"),
            confirmed_by=item.provenance.get("confirmed_by"),
        )
        self.repository.save_assertion(assertion)

    def _record_sources(self, item: Any) -> tuple[EvidenceSourceEvent, SourceExcerpt]:
        provenance = item.provenance
        origin_ref = str(provenance.get("origin_ref") or provenance.get("source") or "unknown")
        source = str(provenance.get("source") or "unknown")
        text = str(provenance.get("citation") or origin_ref)
        digest = self._digest(f"{source}:{origin_ref}:{text}")
        event = EvidenceSourceEvent(
            event_id=f"source:{digest}",
            project_id=self.project_id,
            source=source,
            origin_ref=origin_ref,
            submitted_by=str(provenance.get("submitted_by") or "unknown"),
            submitted_by_role=provenance.get("submitted_by_role"),
            received_at=str(provenance.get("received_at")),
            content=text,
            content_hash=digest,
        )
        excerpt = SourceExcerpt(
            excerpt_id=f"excerpt:{digest}",
            project_id=self.project_id,
            source=source,
            origin_ref=origin_ref,
            text=text,
            snippet_hash=digest,
            source_event_id=event.event_id,
            page_ref=provenance.get("citation"),
        )
        self.repository.save_source_event(event)
        self.repository.save_excerpt(excerpt)
        return event, excerpt

    def _assertion_state(self, item: Any) -> AssertionState:
        state = item.provenance.get("semantic_state", "proposed")
        if state == "accepted":
            return AssertionState.ACCEPTED
        if state == "rejected":
            return AssertionState.REJECTED
        if state == "not_assessed":
            return AssertionState.NOT_ASSESSED
        return AssertionState.STAGED

    def _assertion_id(self, item: Any) -> str:
        if hasattr(item, "node_id"):
            return f"node:{item.node_id}"
        return f"edge:{item.edge_id}"

    def _provenance_id(self, item: Any) -> str:
        provenance = item.provenance
        raw = "|".join(
            str(provenance.get(key) or "")
            for key in ("source", "origin_ref", "submitted_by", "received_at", "citation")
        )
        return f"provenance:{self._digest(raw)}"

    @staticmethod
    def _digest(value: str) -> str:
        return sha256(value.encode("utf-8")).hexdigest()[:16]
