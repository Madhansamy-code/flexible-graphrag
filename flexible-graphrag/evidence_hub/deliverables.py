"""Generate IBRA deliverables from the fluid semantic graph."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List

from .profiles import AssessmentProfile
from .semantic_layer import FluidSemanticLayer, SemanticEdge, SemanticNode


@dataclass
class Deliverable:
    artifact_id: str
    title: str
    caveats: List[str]
    entries: List[Dict[str, Any]]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "artifact_id": self.artifact_id,
            "title": self.title,
            "caveats": self.caveats,
            "entries": self.entries,
        }


class IBRADeliverableGenerator:
    """Build proposal deliverables from Risk/Evidence/FR/Zone graph links."""

    def __init__(self, layer: FluidSemanticLayer):
        self.layer = layer

    def generate(self, profile: AssessmentProfile) -> Dict[str, Any]:
        caveats = self._caveats(profile)
        artifacts = [
            self._risk_register(caveats),
            self._vulnerability_register(caveats),
            self._treatment_memo(caveats),
            self._architecture_risk_view(caveats),
            self._roadmap(profile, caveats),
        ]
        return {
            "profile_id": profile.profile_id,
            "profile_name": profile.name,
            "artifacts": [artifact.to_dict() for artifact in artifacts],
        }

    def _risk_register(self, caveats: List[str]) -> Deliverable:
        entries = []
        for risk in self._nodes("Risk"):
            entries.append({
                "risk_id": risk.node_id,
                "scenario": risk.properties.get("summary") or risk.properties.get("name") or risk.node_id,
                "affected_assets": self._linked_targets(risk.node_id, "risk_affects_asset"),
                "affected_zones": self._linked_targets(risk.node_id, "risk_affects_zone"),
                "frs": self._linked_frs(risk.node_id),
                "evidence_refs": self._evidence_refs(risk.node_id),
                "confidence": risk.provenance.get("confidence"),
                "provenance": risk.provenance,
            })
        return Deliverable("ot_cyber_risk_register", "OT Cyber Risk Register", caveats, entries)

    def _vulnerability_register(self, caveats: List[str]) -> Deliverable:
        entries = []
        for risk in self._nodes("Risk"):
            entries.append({
                "vulnerability_id": f"VULN-{risk.node_id}",
                "basis": risk.properties.get("vulnerability") or risk.properties.get("summary") or "Evidence-derived vulnerability hypothesis",
                "risk_id": risk.node_id,
                "evidence_refs": self._evidence_refs(risk.node_id),
                "validation_state": "not validated by testing",
                "provenance": risk.provenance,
            })
        return Deliverable("vulnerability_analysis_register", "Vulnerability Analysis Register", caveats, entries)

    def _treatment_memo(self, caveats: List[str]) -> Deliverable:
        entries = []
        for risk in self._nodes("Risk"):
            entries.append({
                "risk_id": risk.node_id,
                "residual_risk": risk.properties.get("residual_risk", "candidate"),
                "recommended_treatment": risk.properties.get("treatment", "Confirm evidence basis and define interim mitigation owner."),
                "frs": self._linked_frs(risk.node_id),
                "evidence_refs": self._evidence_refs(risk.node_id),
                "provenance": risk.provenance,
            })
        return Deliverable("major_residual_risk_treatment_memo", "Major Residual Risk Treatment Memo", caveats, entries)

    def _architecture_risk_view(self, caveats: List[str]) -> Deliverable:
        entries = []
        zones = self._nodes("Zone")
        for zone in zones:
            entries.append({
                "zone_id": zone.node_id,
                "zone_name": zone.properties.get("name", zone.node_id),
                "conduits": self._conduits_for_zone(zone.node_id),
                "risks": self._linked_sources(zone.node_id, "risk_affects_zone"),
                "evidence_refs": self._evidence_refs(zone.node_id),
                "provenance": zone.provenance,
            })
        return Deliverable("interim_architecture_risk_view", "Interim Architecture Risk View", caveats, entries)

    def _roadmap(self, profile: AssessmentProfile, caveats: List[str]) -> Deliverable:
        entries = []
        for fr in [f"FR{i}" for i in range(1, 8)]:
            coverage = self.layer.query_fr_coverage(fr)
            if coverage["evidence"]:
                status = "candidate_supported"
                action = "Review evidence quality and confirm assessment conclusion."
            else:
                status = "gap"
                action = f"Collect and normalise evidence for {fr}; keep SL-T/SR-RE out of scope for {profile.profile_id}."
            entries.append({"fr": fr, "status": status, "recommended_next_step": action})
        return Deliverable("roadmap_to_full_iec62443", "Roadmap to Full IEC 62443", caveats, entries)

    def _evidence_refs(self, item_id: str) -> List[Dict[str, Any]]:
        refs = []
        for edge in self.layer.edges.values():
            if edge.edge_type != "supported_by_evidence":
                continue
            evidence_id = edge.target_id if edge.source_id == item_id else edge.source_id
            evidence = self.layer.nodes.get(evidence_id)
            if evidence and evidence.node_type.lower() == "evidence":
                refs.append(self._evidence_ref(evidence))
        return refs

    def _linked_frs(self, item_id: str) -> List[str]:
        return sorted({
            edge.target_id.upper()
            for edge in self.layer.edges.values()
            if edge.edge_type == "relates_to_fr" and edge.source_id == item_id
        })

    def _linked_targets(self, item_id: str, edge_type: str) -> List[str]:
        return sorted(edge.target_id for edge in self.layer.edges.values() if edge.edge_type == edge_type and edge.source_id == item_id)

    def _linked_sources(self, item_id: str, edge_type: str) -> List[str]:
        return sorted(edge.source_id for edge in self.layer.edges.values() if edge.edge_type == edge_type and edge.target_id == item_id)

    def _conduits_for_zone(self, zone_id: str) -> List[str]:
        return sorted({
            edge.source_id if edge.target_id == zone_id else edge.target_id
            for edge in self.layer.edges.values()
            if edge.edge_type == "connects_zone" and zone_id in (edge.source_id, edge.target_id)
        })

    def _nodes(self, node_type: str) -> List[SemanticNode]:
        return [node for node in self.layer.nodes.values() if node.node_type.lower() == node_type.lower()]

    @staticmethod
    def _evidence_ref(evidence: SemanticNode) -> Dict[str, Any]:
        return {
            "evidence_id": evidence.node_id,
            "summary": evidence.properties.get("summary"),
            "citation": evidence.provenance.get("citation"),
            "origin_ref": evidence.provenance.get("origin_ref"),
            "submitted_by": evidence.provenance.get("submitted_by"),
        }

    @staticmethod
    def _caveats(profile: AssessmentProfile) -> List[str]:
        caveats = list(profile.notes)
        if profile.profile_id == "ibra_interim":
            caveats.append("Indicative output generated from documentation-led, non-intrusive evidence; no VAPT validation.")
        return caveats
