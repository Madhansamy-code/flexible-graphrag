"""Typed contracts for the agentic evidence runtime."""

from dataclasses import asdict, dataclass, field, fields
from enum import Enum
from typing import Any, Dict, List, Optional, Type, TypeVar, Union, get_args, get_origin

from .provenance import utc_now_iso


class RunState(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    WAITING_REVIEW = "waiting_review"
    COMPLETED = "completed"
    FAILED = "failed"


class StepState(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class AssertionState(str, Enum):
    STAGED = "staged"
    NEEDS_REVIEW = "needs_review"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    NOT_ASSESSED = "not_assessed"
    PROMOTED = "promoted"


class ReviewState(str, Enum):
    OPEN = "open"
    RESOLVED = "resolved"
    SUPERSEDED = "superseded"


class DecisionAction(str, Enum):
    ACCEPT = "accept"
    REJECT = "reject"
    EDIT = "edit"
    NOT_ASSESSED = "not_assessed"
    AUTO_ACCEPT = "auto_accept"


T = TypeVar("T", bound="RuntimeRecord")


class RuntimeRecord:
    """Small JSON-friendly dataclass mixin."""

    def to_dict(self) -> Dict[str, Any]:
        return _normalise(asdict(self))

    @classmethod
    def from_dict(cls: Type[T], data: Dict[str, Any]) -> T:
        values = dict(data)
        for item in fields(cls):
            if item.name not in values or values[item.name] is None:
                continue
            enum_cls = _enum_type(item.type)
            if enum_cls and not isinstance(values[item.name], enum_cls):
                values[item.name] = enum_cls(values[item.name])
        return cls(**values)


def _normalise(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {key: _normalise(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_normalise(item) for item in value]
    return value


def _enum_type(annotation: Any) -> Optional[Type[Enum]]:
    if isinstance(annotation, type) and issubclass(annotation, Enum):
        return annotation
    if get_origin(annotation) is Union:
        args = get_args(annotation)
        return next((item for item in args if isinstance(item, type) and issubclass(item, Enum)), None)
    return None


@dataclass
class EvidenceSourceEvent(RuntimeRecord):
    event_id: str
    project_id: str
    source: str
    origin_ref: str
    submitted_by: str
    content: str
    content_hash: str
    submitted_by_role: Optional[str] = None
    received_at: str = field(default_factory=utc_now_iso)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class SourceExcerpt(RuntimeRecord):
    excerpt_id: str
    project_id: str
    source: str
    origin_ref: str
    text: str
    snippet_hash: str
    source_event_id: Optional[str] = None
    page_ref: Optional[str] = None
    start_offset: Optional[int] = None
    end_offset: Optional[int] = None
    created_at: str = field(default_factory=utc_now_iso)


@dataclass
class EvidenceAssertion(RuntimeRecord):
    assertion_id: str
    project_id: str
    assertion_type: str
    subject_id: str
    predicate: str
    object_id: Optional[str] = None
    properties: Dict[str, Any] = field(default_factory=dict)
    state: AssertionState = AssertionState.STAGED
    source_event_id: Optional[str] = None
    excerpt_ids: List[str] = field(default_factory=list)
    provenance_ids: List[str] = field(default_factory=list)
    confidence: Optional[float] = None
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    confirmed_by: Optional[str] = None
    promoted_at: Optional[str] = None

    def has_required_provenance(self) -> bool:
        return bool(self.source_event_id and self.excerpt_ids and self.provenance_ids)


@dataclass
class AgentStep(RuntimeRecord):
    step_id: str
    run_id: str
    name: str
    state: StepState = StepState.PENDING
    input_ids: List[str] = field(default_factory=list)
    output_ids: List[str] = field(default_factory=list)
    error: Optional[str] = None
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)


@dataclass
class AgentRun(RuntimeRecord):
    run_id: str
    project_id: str
    source_event_id: str
    state: RunState = RunState.PENDING
    step_ids: List[str] = field(default_factory=list)
    review_packet_id: Optional[str] = None
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    error: Optional[str] = None


@dataclass
class ReviewItem(RuntimeRecord):
    review_item_id: str
    project_id: str
    assertion_ids: List[str]
    summary: str
    excerpt_ids: List[str] = field(default_factory=list)
    state: ReviewState = ReviewState.OPEN
    decision: Optional[DecisionAction] = None
    reason: Optional[str] = None
    resolved_by: Optional[str] = None
    resolved_at: Optional[str] = None
    created_at: str = field(default_factory=utc_now_iso)


@dataclass
class ReviewPacket(RuntimeRecord):
    packet_id: str
    project_id: str
    run_id: str
    item_ids: List[str]
    at_a_glance: Dict[str, Any] = field(default_factory=dict)
    state: ReviewState = ReviewState.OPEN
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
