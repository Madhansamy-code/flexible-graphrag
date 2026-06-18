"""Fluid semantic layer for OT evidence-hub assertions."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional

from .persistence import EvidenceRuntimeRepository
from .provenance import crystallise, provenance_metadata
from .semantic_repository import SemanticRepositoryMirror


CORE_NODE_TYPES = {"Evidence", "Asset", "Zone", "Conduit", "Risk", "FR"}
CORE_EDGE_TYPES = {
    "relates_to_fr",
    "concerns_asset",
    "in_zone",
    "connects_zone",
    "supported_by_evidence",
    "risk_affects_zone",
}


@dataclass
class SemanticNode:
    node_id: str
    node_type: str
    properties: Dict[str, Any] = field(default_factory=dict)
    provenance: Dict[str, Any] = field(default_factory=dict)

    @property
    def semantic_state(self) -> str:
        return str(self.provenance.get("semantic_state", "proposed"))


@dataclass
class SemanticEdge:
    edge_id: str
    source_id: str
    target_id: str
    edge_type: str
    properties: Dict[str, Any] = field(default_factory=dict)
    provenance: Dict[str, Any] = field(default_factory=dict)

    @property
    def semantic_state(self) -> str:
        return str(self.provenance.get("semantic_state", "proposed"))


class FluidSemanticLayer:
    """Staging graph for partial, proposed, and accepted evidence assertions.

    The layer recognises the core EVD/Asset/Zone/Conduit/FR/Risk vocabulary but
    does not reject novel customer-specific types or properties.
    """

    def __init__(
        self,
        repository: Optional[EvidenceRuntimeRepository] = None,
        project_id: str = "default",
    ):
        self.nodes: Dict[str, SemanticNode] = {}
        self.edges: Dict[str, SemanticEdge] = {}
        self.project_id = project_id
        self._repository_mirror = (
            SemanticRepositoryMirror(repository, project_id) if repository else None
        )

    def propose_node(
        self,
        node_id: str,
        node_type: str,
        *,
        source: str,
        submitted_by: str,
        submitted_by_role: Optional[str] = None,
        origin_ref: Optional[str] = None,
        properties: Optional[Dict[str, Any]] = None,
        confidence: Optional[float] = None,
        citation: Optional[str] = None,
    ) -> SemanticNode:
        requested_id = node_id
        if node_id in self.nodes:
            node_id = self._next_proposal_id(node_id, self.nodes)
            properties = {"proposed_original_id": requested_id, **dict(properties or {})}
        node = SemanticNode(
            node_id=node_id,
            node_type=node_type,
            properties=dict(properties or {}),
            provenance=provenance_metadata(
                source=source,
                submitted_by=submitted_by,
                submitted_by_role=submitted_by_role,
                origin_ref=origin_ref,
                confidence=confidence,
                citation=citation,
            ),
        )
        self.nodes[node_id] = node
        if self._repository_mirror:
            self._repository_mirror.record_node(node)
        return node

    def propose_edge(
        self,
        edge_id: str,
        source_id: str,
        target_id: str,
        edge_type: str,
        *,
        source: str,
        submitted_by: str,
        submitted_by_role: Optional[str] = None,
        origin_ref: Optional[str] = None,
        properties: Optional[Dict[str, Any]] = None,
        confidence: Optional[float] = None,
        citation: Optional[str] = None,
    ) -> SemanticEdge:
        requested_id = edge_id
        if edge_id in self.edges:
            edge_id = self._next_proposal_id(edge_id, self.edges)
            properties = {"proposed_original_id": requested_id, **dict(properties or {})}
        edge = SemanticEdge(
            edge_id=edge_id,
            source_id=source_id,
            target_id=target_id,
            edge_type=edge_type,
            properties=dict(properties or {}),
            provenance=provenance_metadata(
                source=source,
                submitted_by=submitted_by,
                submitted_by_role=submitted_by_role,
                origin_ref=origin_ref,
                confidence=confidence,
                citation=citation,
            ),
        )
        self.edges[edge_id] = edge
        if self._repository_mirror:
            self._repository_mirror.record_edge(edge)
        return edge

    def accept(self, item_id: str, *, confirmed_by: str) -> SemanticNode | SemanticEdge:
        item = self.nodes.get(item_id) or self.edges.get(item_id)
        if item is None:
            raise KeyError(item_id)
        item.provenance = crystallise(item.provenance, confirmed_by=confirmed_by)
        if self._repository_mirror:
            self._repository_mirror.record_acceptance(item, confirmed_by=confirmed_by)
        return item

    def resolve(
        self,
        item_id: str,
        *,
        state: str,
        confirmed_by: str,
        properties: Optional[Dict[str, Any]] = None,
    ) -> SemanticNode | SemanticEdge:
        if state == "accepted":
            item = self.accept(item_id, confirmed_by=confirmed_by)
        else:
            item = self.nodes.get(item_id) or self.edges.get(item_id)
            if item is None:
                raise KeyError(item_id)
            item.provenance.update({
                "semantic_state": state,
                "accepted": False,
                "confirmed_by": confirmed_by,
            })
        if properties:
            item.properties.update(properties)
        if self._repository_mirror:
            self._repository_mirror.record_item(item)
        return item

    def query_fr_coverage(self, fr_id: str) -> Dict[str, List[Any]]:
        related_edges = [
            edge for edge in self.edges.values()
            if edge.edge_type == "relates_to_fr" and edge.target_id.upper() == fr_id.upper()
        ]
        evidence_ids = {
            edge.source_id
            for edge in related_edges
            if self.nodes.get(edge.source_id, None)
            and self.nodes[edge.source_id].node_type.lower() == "evidence"
        }
        risk_ids = {
            edge.source_id
            for edge in related_edges
            if self.nodes.get(edge.source_id, None)
            and self.nodes[edge.source_id].node_type.lower() == "risk"
        }
        return {
            "fr": fr_id,
            "edges": related_edges,
            "evidence": [self.nodes[item_id] for item_id in sorted(evidence_ids)],
            "risks": [self.nodes[item_id] for item_id in sorted(risk_ids)],
        }

    def query_provenance(
        self,
        *,
        source: Optional[str] = None,
        submitted_by: Optional[str] = None,
        semantic_state: Optional[str] = None,
    ) -> List[SemanticNode | SemanticEdge]:
        items: Iterable[SemanticNode | SemanticEdge] = [
            *self.nodes.values(),
            *self.edges.values(),
        ]
        results = []
        for item in items:
            provenance = item.provenance
            if source and provenance.get("source") != source:
                continue
            if submitted_by and provenance.get("submitted_by") != submitted_by:
                continue
            if semantic_state and provenance.get("semantic_state") != semantic_state:
                continue
            results.append(item)
        return results

    @staticmethod
    def _next_proposal_id(item_id: str, existing_items: Dict[str, Any]) -> str:
        index = 1
        candidate = f"{item_id}:proposal:{index}"
        while candidate in existing_items:
            index += 1
            candidate = f"{item_id}:proposal:{index}"
        return candidate
