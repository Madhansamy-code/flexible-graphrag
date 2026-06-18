"""Conflict governance for staged evidence-hub assertions."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional

from .provenance import crystallise
from .semantic_layer import FluidSemanticLayer, SemanticEdge, SemanticNode


REVIEW_EDGE_TYPES = {
    "relates_to_fr",
    "in_zone",
    "connects_zone",
    "risk_affects_zone",
    "supported_by_evidence",
}


@dataclass
class GovernanceDecision:
    item_id: str
    action: str
    requires_review: bool
    reason: str
    detail: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "item_id": self.item_id,
            "action": self.action,
            "requires_review": self.requires_review,
            "reason": self.reason,
            "detail": self.detail,
        }


class ConflictGovernance:
    """Apply evidence-integrity rules to proposed semantic assertions."""

    def __init__(self, layer: FluidSemanticLayer, *, confidence_threshold: float = 0.86):
        self.layer = layer
        self.confidence_threshold = confidence_threshold

    def review(self, item_ids: Optional[Iterable[str]] = None) -> Dict[str, Any]:
        items = self._items(item_ids)
        decisions = [self._decide(item) for item in items]
        return {
            "at_a_glance": self._summary(decisions),
            "decisions": [decision.to_dict() for decision in decisions],
        }

    def resolve(
        self,
        item_id: str,
        *,
        action: str,
        reviewer: str,
        properties: Optional[Dict[str, Any]] = None,
    ) -> SemanticNode | SemanticEdge:
        state = {
            "accept": "accepted",
            "reject": "rejected",
            "not_assessed": "not_assessed",
            "edit": "accepted",
        }.get(action)
        if state is None:
            raise ValueError(f"Unsupported review action: {action}")
        return self.layer.resolve(item_id, state=state, confirmed_by=reviewer, properties=properties)

    def _decide(self, item: SemanticNode | SemanticEdge) -> GovernanceDecision:
        if item.semantic_state != "proposed":
            return GovernanceDecision(item_id=self._id(item), action="already_resolved", requires_review=False, reason=item.semantic_state)
        existing = self._existing(item)
        if existing is None:
            return self._new_item_decision(item)
        if isinstance(item, SemanticEdge):
            return self._edge_conflict(item, existing)
        return self._node_conflict(item, existing)

    def _new_item_decision(self, item: SemanticNode | SemanticEdge) -> GovernanceDecision:
        confidence = float(item.provenance.get("confidence", 0))
        consequential = isinstance(item, SemanticEdge) and item.edge_type in REVIEW_EDGE_TYPES
        if confidence >= self.confidence_threshold and not consequential:
            self.layer.accept(self._id(item), confirmed_by="governance:auto")
            return GovernanceDecision(self._id(item), "auto_accept", False, "high_confidence_non_conflicting")
        return GovernanceDecision(self._id(item), "review", True, "consequential_or_low_confidence")

    def _node_conflict(self, item: SemanticNode, existing: SemanticNode) -> GovernanceDecision:
        conflicts, blanks, same = self._compare_properties(existing.properties, item.properties)
        if conflicts:
            return self._conflict(item.node_id, existing.node_id, "conflicting_values", conflicts)
        if blanks and self._is_high_confidence(item):
            existing.properties.update(blanks)
            existing.provenance = crystallise(existing.provenance, confirmed_by="governance:auto")
            self.layer.resolve(item.node_id, state="accepted", confirmed_by="governance:auto")
            return GovernanceDecision(item.node_id, "fill_blanks", False, "blank_fields_filled", {"filled": blanks})
        if same:
            self._merge_provenance(existing, item)
            return GovernanceDecision(item.node_id, "merge_provenance", False, "same_value_assertion", {"same": same})
        return GovernanceDecision(item.node_id, "review", True, "no_auto_policy_match")

    def _edge_conflict(self, item: SemanticEdge, existing: SemanticEdge) -> GovernanceDecision:
        same_link = (
            item.source_id == existing.source_id
            and item.target_id == existing.target_id
            and item.edge_type == existing.edge_type
        )
        if same_link:
            self._merge_provenance(existing, item)
            return GovernanceDecision(item.edge_id, "merge_provenance", False, "same_relationship")
        return self._conflict(item.edge_id, existing.edge_id, "relationship_change", {
            "old": self._edge_detail(existing),
            "new": self._edge_detail(item),
        })

    def _existing(self, item: SemanticNode | SemanticEdge) -> Optional[SemanticNode | SemanticEdge]:
        original_id = item.properties.get("proposed_original_id")
        if not original_id:
            return None
        if isinstance(item, SemanticNode):
            return self.layer.nodes.get(original_id)
        return self.layer.edges.get(original_id)

    def _items(self, item_ids: Optional[Iterable[str]]) -> List[SemanticNode | SemanticEdge]:
        if item_ids is None:
            return [*self.layer.nodes.values(), *self.layer.edges.values()]
        items = []
        for item_id in item_ids:
            item = self.layer.nodes.get(item_id) or self.layer.edges.get(item_id)
            if item is not None:
                items.append(item)
        return items

    @staticmethod
    def _compare_properties(existing: Dict[str, Any], proposed: Dict[str, Any]) -> tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
        conflicts, blanks, same = {}, {}, {}
        for key, value in proposed.items():
            if key == "proposed_original_id":
                continue
            current = existing.get(key)
            if current in (None, "") and value not in (None, ""):
                blanks[key] = value
            elif current == value:
                same[key] = value
            elif value not in (None, ""):
                conflicts[key] = {"old": current, "new": value}
        return conflicts, blanks, same

    @staticmethod
    def _summary(decisions: List[GovernanceDecision]) -> Dict[str, int]:
        return {
            "auto_accepted": sum(1 for item in decisions if item.action == "auto_accept"),
            "blank_fills": sum(1 for item in decisions if item.action == "fill_blanks"),
            "merged": sum(1 for item in decisions if item.action == "merge_provenance"),
            "needs_review": sum(1 for item in decisions if item.requires_review),
            "rejected_by_policy": sum(1 for item in decisions if item.action == "reject"),
        }

    @staticmethod
    def _merge_provenance(existing: SemanticNode | SemanticEdge, item: SemanticNode | SemanticEdge) -> None:
        merged = existing.provenance.setdefault("merged_assertions", [])
        merged.append({"item_id": ConflictGovernance._id(item), "provenance": dict(item.provenance)})
        item.provenance.update({"semantic_state": "accepted", "accepted": True, "confirmed_by": "governance:auto"})

    @staticmethod
    def _conflict(item_id: str, existing_id: str, reason: str, detail: Dict[str, Any]) -> GovernanceDecision:
        return GovernanceDecision(item_id, "review_conflict", True, reason, {"existing_id": existing_id, **detail})

    @staticmethod
    def _edge_detail(edge: SemanticEdge) -> Dict[str, str]:
        return {"source_id": edge.source_id, "target_id": edge.target_id, "edge_type": edge.edge_type}

    @staticmethod
    def _is_high_confidence(item: SemanticNode | SemanticEdge) -> bool:
        return float(item.provenance.get("confidence", 0)) >= 0.86

    @staticmethod
    def _id(item: SemanticNode | SemanticEdge) -> str:
        return item.node_id if isinstance(item, SemanticNode) else item.edge_id
