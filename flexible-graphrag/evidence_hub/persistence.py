"""Repository adapters for durable agentic evidence state."""

from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Dict, Generic, Iterable, Optional, Protocol, Type, TypeVar
import json

from .contracts import (
    AgentRun,
    AgentStep,
    EvidenceAssertion,
    EvidenceSourceEvent,
    ReviewItem,
    ReviewPacket,
    SourceExcerpt,
)


RecordT = TypeVar(
    "RecordT",
    AgentRun,
    AgentStep,
    EvidenceAssertion,
    EvidenceSourceEvent,
    ReviewItem,
    ReviewPacket,
    SourceExcerpt,
)


class EvidenceRuntimeRepository(Protocol):
    def save_source_event(self, event: EvidenceSourceEvent) -> EvidenceSourceEvent: ...
    def get_source_event(self, event_id: str) -> Optional[EvidenceSourceEvent]: ...
    def list_source_events(self, project_id: Optional[str] = None) -> list[EvidenceSourceEvent]: ...
    def save_excerpt(self, excerpt: SourceExcerpt) -> SourceExcerpt: ...
    def get_excerpt(self, excerpt_id: str) -> Optional[SourceExcerpt]: ...
    def list_excerpts(self, project_id: Optional[str] = None) -> list[SourceExcerpt]: ...
    def save_assertion(self, assertion: EvidenceAssertion) -> EvidenceAssertion: ...
    def get_assertion(self, assertion_id: str) -> Optional[EvidenceAssertion]: ...
    def list_assertions(self, project_id: Optional[str] = None) -> list[EvidenceAssertion]: ...
    def save_run(self, run: AgentRun) -> AgentRun: ...
    def get_run(self, run_id: str) -> Optional[AgentRun]: ...
    def list_runs(self, project_id: Optional[str] = None) -> list[AgentRun]: ...
    def save_step(self, step: AgentStep) -> AgentStep: ...
    def get_step(self, step_id: str) -> Optional[AgentStep]: ...
    def list_steps(self, run_id: Optional[str] = None) -> list[AgentStep]: ...
    def save_review_item(self, item: ReviewItem) -> ReviewItem: ...
    def get_review_item(self, review_item_id: str) -> Optional[ReviewItem]: ...
    def list_review_items(self, project_id: Optional[str] = None) -> list[ReviewItem]: ...
    def save_review_packet(self, packet: ReviewPacket) -> ReviewPacket: ...
    def get_review_packet(self, packet_id: str) -> Optional[ReviewPacket]: ...
    def list_review_packets(self, project_id: Optional[str] = None) -> list[ReviewPacket]: ...


class InMemoryEvidenceRepository:
    """Repository useful for tests and future DB adapter parity."""

    _types: Dict[str, Type] = {
        "source_events": EvidenceSourceEvent,
        "excerpts": SourceExcerpt,
        "assertions": EvidenceAssertion,
        "runs": AgentRun,
        "steps": AgentStep,
        "review_items": ReviewItem,
        "review_packets": ReviewPacket,
    }

    def __init__(self):
        self._state: Dict[str, Dict[str, dict]] = {name: {} for name in self._types}

    def save_source_event(self, event: EvidenceSourceEvent) -> EvidenceSourceEvent:
        return self._save("source_events", event.event_id, event)

    def get_source_event(self, event_id: str) -> Optional[EvidenceSourceEvent]:
        return self._get("source_events", event_id)

    def list_source_events(self, project_id: Optional[str] = None) -> list[EvidenceSourceEvent]:
        return self._list("source_events", project_id)

    def save_excerpt(self, excerpt: SourceExcerpt) -> SourceExcerpt:
        return self._save("excerpts", excerpt.excerpt_id, excerpt)

    def get_excerpt(self, excerpt_id: str) -> Optional[SourceExcerpt]:
        return self._get("excerpts", excerpt_id)

    def list_excerpts(self, project_id: Optional[str] = None) -> list[SourceExcerpt]:
        return self._list("excerpts", project_id)

    def save_assertion(self, assertion: EvidenceAssertion) -> EvidenceAssertion:
        self._validate_assertion(assertion)
        return self._save("assertions", assertion.assertion_id, assertion)

    def get_assertion(self, assertion_id: str) -> Optional[EvidenceAssertion]:
        return self._get("assertions", assertion_id)

    def list_assertions(self, project_id: Optional[str] = None) -> list[EvidenceAssertion]:
        return self._list("assertions", project_id)

    def save_run(self, run: AgentRun) -> AgentRun:
        return self._save("runs", run.run_id, run)

    def get_run(self, run_id: str) -> Optional[AgentRun]:
        return self._get("runs", run_id)

    def list_runs(self, project_id: Optional[str] = None) -> list[AgentRun]:
        return self._list("runs", project_id)

    def save_step(self, step: AgentStep) -> AgentStep:
        return self._save("steps", step.step_id, step)

    def get_step(self, step_id: str) -> Optional[AgentStep]:
        return self._get("steps", step_id)

    def list_steps(self, run_id: Optional[str] = None) -> list[AgentStep]:
        steps = self._list("steps")
        return [step for step in steps if run_id is None or step.run_id == run_id]

    def save_review_item(self, item: ReviewItem) -> ReviewItem:
        return self._save("review_items", item.review_item_id, item)

    def get_review_item(self, review_item_id: str) -> Optional[ReviewItem]:
        return self._get("review_items", review_item_id)

    def list_review_items(self, project_id: Optional[str] = None) -> list[ReviewItem]:
        return self._list("review_items", project_id)

    def save_review_packet(self, packet: ReviewPacket) -> ReviewPacket:
        return self._save("review_packets", packet.packet_id, packet)

    def get_review_packet(self, packet_id: str) -> Optional[ReviewPacket]:
        return self._get("review_packets", packet_id)

    def list_review_packets(self, project_id: Optional[str] = None) -> list[ReviewPacket]:
        return self._list("review_packets", project_id)

    def _save(self, bucket: str, record_id: str, record: RecordT) -> RecordT:
        self._state[bucket][record_id] = record.to_dict()
        self._persist()
        return record

    def _get(self, bucket: str, record_id: str) -> Optional[RecordT]:
        payload = self._state[bucket].get(record_id)
        return self._types[bucket].from_dict(payload) if payload else None

    def _list(self, bucket: str, project_id: Optional[str] = None) -> list[RecordT]:
        records = [self._types[bucket].from_dict(item) for item in self._state[bucket].values()]
        return [item for item in records if project_id is None or getattr(item, "project_id", None) == project_id]

    def _persist(self) -> None:
        pass

    @staticmethod
    def _validate_assertion(assertion: EvidenceAssertion) -> None:
        if assertion.state.value in {"accepted", "promoted"} and not assertion.has_required_provenance():
            raise ValueError("accepted assertions require source_event_id, excerpt_ids, and provenance_ids")


class JsonFileEvidenceRepository(InMemoryEvidenceRepository):
    """JSON repository with deterministic reload semantics."""

    def __init__(self, storage_path: str | Path):
        self.storage_path = Path(storage_path)
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        super().__init__()
        if self.storage_path.exists():
            self._state = self._load()

    def _persist(self) -> None:
        payload = json.dumps(self._state, indent=2, sort_keys=True)
        with NamedTemporaryFile("w", delete=False, dir=self.storage_path.parent) as handle:
            handle.write(payload)
            handle.write("\n")
            temp_path = Path(handle.name)
        temp_path.replace(self.storage_path)

    def _load(self) -> Dict[str, Dict[str, dict]]:
        with self.storage_path.open("r") as handle:
            loaded = json.load(handle)
        state = {name: {} for name in self._types}
        for bucket, values in loaded.items():
            if bucket in state and isinstance(values, dict):
                state[bucket] = values
        return state


def assertion_ids(records: Iterable[EvidenceAssertion]) -> list[str]:
    return [record.assertion_id for record in records]
