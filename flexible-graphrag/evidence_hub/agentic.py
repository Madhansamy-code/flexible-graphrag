"""Agentic normalisation for arbitrary evidence text."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional

from .profiles import AssessmentProfile
from .semantic_layer import FluidSemanticLayer, SemanticEdge, SemanticNode


CONSEQUENTIAL_EDGE_TYPES = {
    "relates_to_fr",
    "in_zone",
    "connects_zone",
    "risk_affects_zone",
    "supported_by_evidence",
}


@dataclass
class NormalisationResult:
    evidence_id: str
    nodes: List[SemanticNode] = field(default_factory=list)
    edges: List[SemanticEdge] = field(default_factory=list)
    auto_accepted: List[str] = field(default_factory=list)
    review_required: List[str] = field(default_factory=list)
    llm_used: bool = False
    summary: str = ""

    def review_packet(self) -> Dict[str, Any]:
        return {
            "summary": self.summary,
            "at_a_glance": {
                "auto_accepted_count": len(self.auto_accepted),
                "review_required_count": len(self.review_required),
                "llm_used": self.llm_used,
            },
            "review_required": self.review_required,
        }


class AgenticNormaliser:
    """Normalise heterogeneous evidence toward IEC 62443 project concepts."""

    def __init__(
        self,
        layer: FluidSemanticLayer,
        *,
        llm: Any = None,
        auto_accept_threshold: float = 0.86,
    ):
        self.layer = layer
        self.llm = llm
        self.auto_accept_threshold = auto_accept_threshold

    def normalise(
        self,
        text: str,
        *,
        source: str,
        submitted_by: str,
        profile: AssessmentProfile,
        submitted_by_role: Optional[str] = None,
        origin_ref: Optional[str] = None,
        use_llm: bool = True,
    ) -> NormalisationResult:
        llm_payload = self._llm_extract(text, profile) if use_llm else None
        extracted = llm_payload or self._deterministic_extract(text)
        result = self._stage(text, extracted, source, submitted_by, submitted_by_role, origin_ref)
        result.llm_used = llm_payload is not None
        result.summary = self._summary(result, profile)
        return result

    def _stage(
        self,
        text: str,
        extracted: Dict[str, Any],
        source: str,
        submitted_by: str,
        role: Optional[str],
        origin_ref: Optional[str],
    ) -> NormalisationResult:
        evidence_id = extracted.get("evidence_id") or self._evidence_id(source, origin_ref, text)
        citation = extracted.get("citation") or self._citation(origin_ref)
        confidence = float(extracted.get("confidence", 0.74))
        result = NormalisationResult(evidence_id=evidence_id)
        evidence = self._node(evidence_id, "Evidence", source, submitted_by, role, origin_ref, {
            "summary": extracted.get("summary") or text[:240],
            "agentic": True,
        }, confidence, citation)
        result.nodes.append(evidence)
        self._classify(evidence.node_id, confidence, False, result)
        self._stage_entities(extracted, result, source, submitted_by, role, origin_ref, citation)
        return result

    def _stage_entities(
        self,
        extracted: Dict[str, Any],
        result: NormalisationResult,
        source: str,
        submitted_by: str,
        role: Optional[str],
        origin_ref: Optional[str],
        citation: str,
    ) -> None:
        for asset in extracted.get("assets", []):
            result.nodes.append(self._entity_node(asset, "Asset", source, submitted_by, role, origin_ref, citation))
            result.edges.append(self._edge(result.evidence_id, asset["id"], "concerns_asset", source, submitted_by, role, origin_ref, 0.78, citation))
        for zone in extracted.get("zones", []):
            result.nodes.append(self._entity_node(zone, "Zone", source, submitted_by, role, origin_ref, citation))
        for risk in extracted.get("risks", []):
            result.nodes.append(self._entity_node(risk, "Risk", source, submitted_by, role, origin_ref, citation))
            result.edges.append(self._edge(risk["id"], result.evidence_id, "supported_by_evidence", source, submitted_by, role, origin_ref, 0.8, citation))
        for fr_id in extracted.get("frs", []):
            result.edges.append(self._edge(result.evidence_id, fr_id, "relates_to_fr", source, submitted_by, role, origin_ref, 0.82, citation))
        for edge in result.edges:
            self._classify(edge.edge_id, edge.provenance.get("confidence", 0), True, result)

    def _entity_node(
        self,
        item: Dict[str, Any],
        node_type: str,
        source: str,
        submitted_by: str,
        role: Optional[str],
        origin_ref: Optional[str],
        citation: str,
    ) -> SemanticNode:
        confidence = float(item.get("confidence", 0.78))
        properties = {key: value for key, value in item.items() if key != "id"}
        return self._node(item["id"], node_type, source, submitted_by, role, origin_ref, properties, confidence, citation)

    def _node(
        self,
        node_id: str,
        node_type: str,
        source: str,
        submitted_by: str,
        role: Optional[str],
        origin_ref: Optional[str],
        properties: Dict[str, Any],
        confidence: float,
        citation: str,
    ) -> SemanticNode:
        return self.layer.propose_node(
            node_id,
            node_type,
            source=source,
            submitted_by=submitted_by,
            submitted_by_role=role,
            origin_ref=origin_ref,
            properties=properties,
            confidence=confidence,
            citation=citation,
        )

    def _edge(
        self,
        source_id: str,
        target_id: str,
        edge_type: str,
        source: str,
        submitted_by: str,
        role: Optional[str],
        origin_ref: Optional[str],
        confidence: float,
        citation: str,
    ) -> SemanticEdge:
        edge_id = f"{source_id}:{edge_type}:{target_id}"
        return self.layer.propose_edge(
            edge_id,
            source_id,
            target_id,
            edge_type,
            source=source,
            submitted_by=submitted_by,
            submitted_by_role=role,
            origin_ref=origin_ref,
            confidence=confidence,
            citation=citation,
        )

    def _classify(self, item_id: str, confidence: float, consequential: bool, result: NormalisationResult) -> None:
        if consequential or confidence < self.auto_accept_threshold:
            result.review_required.append(item_id)
            return
        self.layer.accept(item_id, confirmed_by="agent:auto")
        result.auto_accepted.append(item_id)

    def _llm_extract(self, text: str, profile: AssessmentProfile) -> Optional[Dict[str, Any]]:
        if self.llm is None:
            return None
        prompt = self._prompt(text, profile)
        try:
            response = self.llm.invoke(prompt)
            content = getattr(response, "content", response)
            return self._parse_json(str(content))
        except Exception:
            return None

    def _deterministic_extract(self, text: str) -> Dict[str, Any]:
        return {
            "summary": self._one_line(text),
            "frs": sorted(set(self._find_frs(text))),
            "assets": self._entities(text, "asset", r"\basset[:\s-]+([A-Za-z0-9_. -]{2,40})"),
            "zones": self._entities(text, "zone", r"\bzone[:\s-]+([A-Za-z0-9_. -]{2,40})"),
            "risks": self._risks(text),
            "confidence": 0.88 if self._find_frs(text) else 0.74,
        }

    @staticmethod
    def _entities(text: str, prefix: str, pattern: str) -> List[Dict[str, Any]]:
        entities = []
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            name = match.group(1).splitlines()[0].strip(" .,:;")
            if name:
                entities.append({"id": f"{prefix}:{AgenticNormaliser._slug(name)}", "name": name})
        return entities

    @staticmethod
    def _risks(text: str) -> List[Dict[str, Any]]:
        risks = []
        for match in re.finditer(r"\bR[-_ ]?(\d{1,3})\b", text, flags=re.IGNORECASE):
            risk_id = f"R-{match.group(1).zfill(2)}"
            risks.append({"id": risk_id, "name": risk_id})
        return risks

    @staticmethod
    def _find_frs(text: str) -> Iterable[str]:
        for match in re.finditer(r"\bFR\s*([1-7])\b", text, flags=re.IGNORECASE):
            yield f"FR{match.group(1)}"

    @staticmethod
    def _parse_json(content: str) -> Optional[Dict[str, Any]]:
        match = re.search(r"\{.*\}", content, flags=re.DOTALL)
        if not match:
            return None
        parsed = json.loads(match.group(0))
        return parsed if isinstance(parsed, dict) else None

    @staticmethod
    def _prompt(text: str, profile: AssessmentProfile) -> str:
        return (
            "Normalise this OT cyber evidence toward IEC 62443 FRs and project "
            "entities. Return JSON with summary, frs, assets, zones, risks, "
            f"confidence, citation. Active profile: {profile.profile_id}.\n\n{text}"
        )

    @staticmethod
    def _evidence_id(source: str, origin_ref: Optional[str], text: str) -> str:
        digest = hashlib.sha1(f"{source}|{origin_ref}|{text}".encode()).hexdigest()[:10]
        return f"EVD-AI-{digest}"

    @staticmethod
    def _citation(origin_ref: Optional[str]) -> str:
        return origin_ref or "submitted text"

    @staticmethod
    def _one_line(text: str) -> str:
        return re.sub(r"\s+", " ", text).strip()[:240]

    @staticmethod
    def _slug(value: str) -> str:
        return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")

    @staticmethod
    def _summary(result: NormalisationResult, profile: AssessmentProfile) -> str:
        return (
            f"Agent staged {len(result.nodes)} node(s) and {len(result.edges)} edge(s) "
            f"for {profile.profile_id}; {len(result.review_required)} item(s) need review."
        )
