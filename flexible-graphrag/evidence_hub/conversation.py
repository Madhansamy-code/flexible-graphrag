"""Conversational helpers over the evidence-hub semantic layer."""

from __future__ import annotations

import re
from typing import Dict, Optional

from .profiles import AssessmentProfile
from .semantic_layer import FluidSemanticLayer


STAGES = {"ingestion_review", "mapping", "conflict", "gap", "qa"}


class EvidenceHubConversation:
    def __init__(self, layer: FluidSemanticLayer):
        self.layer = layer

    def answer(
        self,
        message: str,
        *,
        stage: str,
        profile: AssessmentProfile,
        user_id: Optional[str] = None,
    ) -> Dict:
        stage = stage if stage in STAGES else "qa"
        fr_id = self._extract_fr(message)
        risk_id = self._extract_risk(message)

        if fr_id:
            return self._fr_answer(fr_id, stage, profile, user_id)
        if risk_id:
            return self._risk_answer(risk_id, stage, profile, user_id)
        if stage == "gap":
            return self._gap_summary(stage, profile, user_id)
        return self._stage_summary(stage, profile, user_id)

    def _fr_answer(self, fr_id: str, stage: str, profile: AssessmentProfile, user_id: Optional[str]) -> Dict:
        coverage = self.layer.query_fr_coverage(fr_id)
        evidence_count = len(coverage["evidence"])
        risk_count = len(coverage["risks"])
        summary = f"{fr_id.upper()} has {evidence_count} evidence item(s) and {risk_count} risk item(s) in the fluid layer."
        if evidence_count == 0:
            summary += " This is an indicative gap under the active profile."
        return {
            "stage": stage,
            "profile_id": profile.profile_id,
            "intent": "fr_coverage",
            "answer": summary,
            "user_id": user_id,
            "coverage": coverage,
        }

    def _risk_answer(self, risk_id: str, stage: str, profile: AssessmentProfile, user_id: Optional[str]) -> Dict:
        risk = self.layer.nodes.get(risk_id)
        supporting_edges = [
            edge for edge in self.layer.edges.values()
            if edge.source_id == risk_id or edge.target_id == risk_id
        ]
        return {
            "stage": stage,
            "profile_id": profile.profile_id,
            "intent": "risk_support",
            "answer": f"{risk_id} has {len(supporting_edges)} linked semantic assertion(s).",
            "user_id": user_id,
            "risk": risk,
            "edges": supporting_edges,
        }

    def _gap_summary(self, stage: str, profile: AssessmentProfile, user_id: Optional[str]) -> Dict:
        frs = [f"FR{i}" for i in range(1, 8)]
        gaps = [fr for fr in frs if not self.layer.query_fr_coverage(fr)["evidence"]]
        return {
            "stage": stage,
            "profile_id": profile.profile_id,
            "intent": "gap_summary",
            "answer": f"{len(gaps)} foundational requirement(s) currently have no supporting evidence.",
            "user_id": user_id,
            "gaps": gaps,
            "profile_notes": profile.notes,
        }

    def _stage_summary(self, stage: str, profile: AssessmentProfile, user_id: Optional[str]) -> Dict:
        proposed = len(self.layer.query_provenance(semantic_state="proposed"))
        accepted = len(self.layer.query_provenance(semantic_state="accepted"))
        return {
            "stage": stage,
            "profile_id": profile.profile_id,
            "intent": "stage_summary",
            "answer": f"{stage} has {proposed} proposed item(s) and {accepted} accepted item(s).",
            "user_id": user_id,
            "profile_notes": profile.notes,
        }

    @staticmethod
    def _extract_fr(message: str) -> Optional[str]:
        match = re.search(r"\bFR\s*([1-7])\b", message, flags=re.IGNORECASE)
        return f"FR{match.group(1)}" if match else None

    @staticmethod
    def _extract_risk(message: str) -> Optional[str]:
        match = re.search(r"\bR[-_ ]?(\d{1,3})\b", message, flags=re.IGNORECASE)
        return f"R-{match.group(1).zfill(2)}" if match else None
