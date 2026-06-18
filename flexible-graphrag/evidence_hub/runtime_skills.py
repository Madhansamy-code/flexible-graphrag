"""Deterministic skills for the agentic evidence runtime."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from typing import Any, Callable, Dict, Iterable, List, Optional
import json
import re

from .contracts import (
    AssertionState,
    DecisionAction,
    EvidenceAssertion,
    EvidenceSourceEvent,
    ReviewItem,
    ReviewPacket,
    ReviewState,
    SourceExcerpt,
)
from .provenance import utc_now_iso


CONSEQUENTIAL_PREDICATES = {
    "relates_to_fr",
    "in_zone",
    "connects_zone",
    "risk_affects_zone",
    "supported_by_evidence",
}


@dataclass
class ExtractedEvidence:
    assertions: List[EvidenceAssertion]
    llm_used: bool = False
    llm_error: Optional[str] = None


@dataclass
class VerifiedEvidence:
    assertions: List[EvidenceAssertion]
    excerpts: List[SourceExcerpt]


@dataclass
class GovernedEvidence:
    assertions: List[EvidenceAssertion]
    review_items: List[ReviewItem]


class SkillRegistry:
    def __init__(self):
        self._skills: Dict[str, Callable[..., Any]] = {}

    def register(self, name: str, skill: Callable[..., Any]) -> None:
        self._skills[name] = skill

    def run(self, name: str, *args: Any, **kwargs: Any) -> Any:
        if name not in self._skills:
            raise KeyError(f"Agent skill is not registered: {name}")
        return self._skills[name](*args, **kwargs)


class ClassifierSkill:
    def __call__(self, event: EvidenceSourceEvent) -> Dict[str, Any]:
        text = event.content.lower()
        tags = []
        for token in ("fr", "risk", "asset", "zone", "conduit"):
            if token in text:
                tags.append(token)
        return {"tags": tags, "needs_extraction": bool(tags)}


class ExtractorSkill:
    def __init__(self, llm: Any = None):
        self.llm = llm

    def __call__(self, event: EvidenceSourceEvent) -> ExtractedEvidence:
        payload, llm_used, llm_error = self._llm_payload(event.content)
        payload = payload or self._deterministic_payload(event.content)
        assertions = self._assertions(event, payload)
        return ExtractedEvidence(assertions=assertions, llm_used=llm_used, llm_error=llm_error)

    def _llm_payload(self, text: str) -> tuple[Optional[Dict[str, Any]], bool, Optional[str]]:
        if self.llm is None:
            return None, False, None
        try:
            response = self.llm.invoke(text)
            content = getattr(response, "content", response)
            match = re.search(r"\{.*\}", str(content), flags=re.DOTALL)
            if not match:
                return None, True, "llm_invalid_json"
            parsed = json.loads(match.group(0))
            if not isinstance(parsed, dict):
                return None, True, "llm_invalid_payload"
            return parsed, True, None
        except Exception as exc:
            return None, True, f"llm_error:{type(exc).__name__}"

    def _assertions(self, event: EvidenceSourceEvent, payload: Dict[str, Any]) -> List[EvidenceAssertion]:
        assertions = []
        for asset in payload.get("assets", []):
            assertions.append(self._node(event, "Asset", asset["id"], asset))
        for risk in payload.get("risks", []):
            assertions.append(self._node(event, "Risk", risk["id"], risk))
        for fr_id in payload.get("frs", []):
            assertions.append(self._edge(event, "relates_to_fr", event.event_id, fr_id, {"fr": fr_id}))
        return assertions

    def _node(
        self,
        event: EvidenceSourceEvent,
        assertion_type: str,
        subject_id: str,
        properties: Dict[str, Any],
    ) -> EvidenceAssertion:
        digest = _digest(f"{event.event_id}:node:{assertion_type}:{subject_id}")
        return EvidenceAssertion(
            assertion_id=f"assertion:{digest}",
            project_id=event.project_id,
            assertion_type="node",
            subject_id=subject_id,
            predicate=assertion_type,
            properties=dict(properties),
            confidence=float(properties.get("confidence", 0.88)),
        )

    def _edge(
        self,
        event: EvidenceSourceEvent,
        predicate: str,
        subject_id: str,
        object_id: str,
        properties: Dict[str, Any],
    ) -> EvidenceAssertion:
        digest = _digest(f"{event.event_id}:edge:{predicate}:{object_id}")
        return EvidenceAssertion(
            assertion_id=f"assertion:{digest}",
            project_id=event.project_id,
            assertion_type="edge",
            subject_id=subject_id,
            predicate=predicate,
            object_id=object_id,
            properties=dict(properties),
            confidence=0.82,
        )

    @staticmethod
    def _deterministic_payload(text: str) -> Dict[str, Any]:
        return {
            "frs": sorted(set(_find_frs(text))),
            "assets": _entities(text, "asset", r"\basset[:\s-]+([A-Za-z0-9_. -]{2,40})"),
            "risks": _risks(text),
        }


class SourceVerifierSkill:
    def __call__(self, event: EvidenceSourceEvent, extracted: ExtractedEvidence) -> VerifiedEvidence:
        excerpts = []
        assertions = []
        excerpt = self._excerpt(event)
        excerpts.append(excerpt)
        for assertion in extracted.assertions:
            assertion.source_event_id = event.event_id
            assertion.excerpt_ids = [excerpt.excerpt_id]
            assertion.provenance_ids = [f"provenance:{_digest(event.origin_ref)}"]
            assertion.updated_at = utc_now_iso()
            assertions.append(assertion)
        return VerifiedEvidence(assertions=assertions, excerpts=excerpts)

    @staticmethod
    def _excerpt(event: EvidenceSourceEvent) -> SourceExcerpt:
        snippet = event.content.strip()[:500] or event.origin_ref
        digest = _digest(f"{event.event_id}:{snippet}")
        return SourceExcerpt(
            excerpt_id=f"excerpt:{digest}",
            project_id=event.project_id,
            source=event.source,
            origin_ref=event.origin_ref,
            text=snippet,
            snippet_hash=digest,
            source_event_id=event.event_id,
        )


class GovernorSkill:
    def __call__(self, verified: VerifiedEvidence) -> GovernedEvidence:
        review_items = []
        assertions = []
        for assertion in verified.assertions:
            if self._requires_review(assertion):
                assertion.state = AssertionState.NEEDS_REVIEW
                review_items.append(self._review_item(assertion))
            else:
                assertion.state = AssertionState.ACCEPTED
                assertion.confirmed_by = "agent:auto"
            assertion.updated_at = utc_now_iso()
            assertions.append(assertion)
        return GovernedEvidence(assertions=assertions, review_items=review_items)

    @staticmethod
    def _requires_review(assertion: EvidenceAssertion) -> bool:
        return (
            assertion.assertion_type == "edge"
            or assertion.predicate in CONSEQUENTIAL_PREDICATES
            or assertion.predicate in {"Risk", "FR", "Zone", "Conduit"}
            or float(assertion.confidence or 0) < 0.86
        )

    @staticmethod
    def _review_item(assertion: EvidenceAssertion) -> ReviewItem:
        digest = _digest(assertion.assertion_id)
        target = assertion.object_id or assertion.subject_id
        return ReviewItem(
            review_item_id=f"review:{digest}",
            project_id=assertion.project_id,
            assertion_ids=[assertion.assertion_id],
            excerpt_ids=list(assertion.excerpt_ids),
            summary=f"Review {assertion.predicate} assertion for {target}.",
        )


class ReviewPackagerSkill:
    def __call__(self, run_id: str, project_id: str, governed: GovernedEvidence) -> ReviewPacket:
        open_items = [item.review_item_id for item in governed.review_items if item.state == ReviewState.OPEN]
        accepted = [item for item in governed.assertions if item.state == AssertionState.ACCEPTED]
        digest = _digest(f"{run_id}:{','.join(open_items)}")
        return ReviewPacket(
            packet_id=f"packet:{digest}",
            project_id=project_id,
            run_id=run_id,
            item_ids=open_items,
            at_a_glance={
                "accepted_count": len(accepted),
                "review_required_count": len(open_items),
                "decision_options": [item.value for item in DecisionAction],
            },
        )


def default_skill_registry(llm: Any = None) -> SkillRegistry:
    registry = SkillRegistry()
    registry.register("classifier", ClassifierSkill())
    registry.register("extractor", ExtractorSkill(llm=llm))
    registry.register("source_verifier", SourceVerifierSkill())
    registry.register("governor", GovernorSkill())
    registry.register("review_packager", ReviewPackagerSkill())
    return registry


def _entities(text: str, prefix: str, pattern: str) -> List[Dict[str, Any]]:
    entities = []
    for match in re.finditer(pattern, text, flags=re.IGNORECASE):
        name = match.group(1).splitlines()[0].strip(" .,:;")
        if name:
            entities.append({"id": f"{prefix}:{_slug(name)}", "name": name})
    return entities


def _risks(text: str) -> List[Dict[str, Any]]:
    risks = []
    for match in re.finditer(r"\bR[-_ ]?(\d{1,3})\b", text, flags=re.IGNORECASE):
        risk_id = f"R-{match.group(1).zfill(2)}"
        risks.append({"id": risk_id, "name": risk_id})
    return risks


def _find_frs(text: str) -> Iterable[str]:
    for match in re.finditer(r"\bFR\s*([1-7])\b", text, flags=re.IGNORECASE):
        yield f"FR{match.group(1)}"


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def _digest(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()[:16]
