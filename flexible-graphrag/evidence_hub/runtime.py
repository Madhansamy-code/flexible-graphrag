"""Agentic evidence runtime orchestration."""

from __future__ import annotations

from typing import Any, Optional

from .contracts import AgentRun, AgentStep, EvidenceSourceEvent, RunState, StepState
from .persistence import EvidenceRuntimeRepository
from .provenance import utc_now_iso
from .runtime_skills import (
    ExtractedEvidence,
    GovernedEvidence,
    SkillRegistry,
    VerifiedEvidence,
    default_skill_registry,
)


class AgenticEvidenceRuntime:
    """Runs deterministic evidence skills and persists each checkpoint."""

    def __init__(
        self,
        repository: EvidenceRuntimeRepository,
        *,
        skills: Optional[SkillRegistry] = None,
        llm: Any = None,
    ):
        self.repository = repository
        self.skills = skills or default_skill_registry(llm=llm)

    def start(self, event: EvidenceSourceEvent, *, run_id: Optional[str] = None) -> AgentRun:
        self.repository.save_source_event(event)
        run = self._run(event, run_id)
        self.repository.save_run(run)
        try:
            classification = self._step(run, "classifier", event)
            extracted = self._step(run, "extractor", event)
            verified = self._step(run, "source_verifier", event, extracted)
            governed = self._step(run, "governor", verified)
            packet = self._step(run, "review_packager", run.run_id, event.project_id, governed)
            self._save_outputs(verified, governed, packet)
            run.review_packet_id = packet.packet_id
            run.state = RunState.WAITING_REVIEW if packet.item_ids else RunState.COMPLETED
            run.updated_at = utc_now_iso()
            run.error = self._llm_warning(extracted, classification)
            self.repository.save_run(run)
            return run
        except Exception as exc:
            run.state = RunState.FAILED
            run.error = f"{type(exc).__name__}: {exc}"
            run.updated_at = utc_now_iso()
            self.repository.save_run(run)
            raise

    def _run(self, event: EvidenceSourceEvent, run_id: Optional[str]) -> AgentRun:
        existing_id = run_id or f"run:{event.event_id}"
        existing = self.repository.get_run(existing_id)
        if existing:
            existing.state = RunState.RUNNING
            existing.error = None
            existing.updated_at = utc_now_iso()
            return existing
        return AgentRun(
            run_id=existing_id,
            project_id=event.project_id,
            source_event_id=event.event_id,
            state=RunState.RUNNING,
        )

    def _step(self, run: AgentRun, name: str, *args: Any) -> Any:
        step = self._start_step(run, name)
        try:
            output = self.skills.run(name, *args)
            step.state = StepState.COMPLETED
            step.output_ids = self._output_ids(output)
            step.updated_at = utc_now_iso()
            self.repository.save_step(step)
            return output
        except Exception as exc:
            step.state = StepState.FAILED
            step.error = f"{type(exc).__name__}: {exc}"
            step.updated_at = utc_now_iso()
            self.repository.save_step(step)
            raise

    def _start_step(self, run: AgentRun, name: str) -> AgentStep:
        step_id = f"{run.run_id}:{name}"
        step = self.repository.get_step(step_id) or AgentStep(
            step_id=step_id,
            run_id=run.run_id,
            name=name,
            state=StepState.PENDING,
        )
        step.state = StepState.RUNNING
        step.error = None
        step.updated_at = utc_now_iso()
        self.repository.save_step(step)
        if step_id not in run.step_ids:
            run.step_ids.append(step_id)
            run.updated_at = utc_now_iso()
            self.repository.save_run(run)
        return step

    def _save_outputs(self, verified: VerifiedEvidence, governed: GovernedEvidence, packet: Any) -> None:
        for excerpt in verified.excerpts:
            self.repository.save_excerpt(excerpt)
        for assertion in governed.assertions:
            self.repository.save_assertion(assertion)
        for item in governed.review_items:
            self.repository.save_review_item(item)
        self.repository.save_review_packet(packet)

    @staticmethod
    def _output_ids(output: Any) -> list[str]:
        if isinstance(output, ExtractedEvidence):
            return [item.assertion_id for item in output.assertions]
        if isinstance(output, VerifiedEvidence):
            return [*AgenticEvidenceRuntime._output_ids(output.assertions), *AgenticEvidenceRuntime._output_ids(output.excerpts)]
        if isinstance(output, GovernedEvidence):
            return [*AgenticEvidenceRuntime._output_ids(output.assertions), *AgenticEvidenceRuntime._output_ids(output.review_items)]
        if isinstance(output, list):
            return [AgenticEvidenceRuntime._item_id(item) for item in output]
        item_id = AgenticEvidenceRuntime._item_id(output)
        return [item_id] if item_id else []

    @staticmethod
    def _item_id(item: Any) -> str:
        for attr in ("assertion_id", "excerpt_id", "review_item_id", "packet_id", "event_id"):
            if hasattr(item, attr):
                return str(getattr(item, attr))
        return ""

    @staticmethod
    def _llm_warning(extracted: ExtractedEvidence, classification: Any) -> Optional[str]:
        if extracted.llm_error:
            return extracted.llm_error
        if isinstance(classification, dict) and not classification.get("needs_extraction"):
            return "no_evidence_tags_detected"
        return None
