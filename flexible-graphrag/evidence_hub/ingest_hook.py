"""Dark-launch hook from normal ingestion into the evidence runtime."""

from __future__ import annotations

from hashlib import sha256
from typing import Any, Dict, Optional
import os

from .contracts import EvidenceSourceEvent
from .runtime import AgenticEvidenceRuntime


def agentic_ingest_enabled(settings: Any = None) -> bool:
    configured = getattr(settings, "evidence_hub_agentic_enabled", None) if settings else None
    if configured is not None:
        return bool(configured)
    return os.getenv("EVIDENCE_HUB_AGENTIC_ENABLED", "false").lower() in {"1", "true", "yes"}


def run_agentic_ingest_hook(
    runtime: AgenticEvidenceRuntime,
    *,
    content: str,
    source: str,
    origin_ref: str,
    submitted_by: str,
    submitted_by_role: Optional[str],
    processing_id: str,
    project_id: str = "default",
    enabled: bool = False,
) -> Optional[Dict[str, Any]]:
    if not enabled:
        return None
    event = EvidenceSourceEvent(
        event_id=f"ingest:{processing_id}:{_digest(origin_ref)}",
        project_id=project_id,
        source=source,
        origin_ref=origin_ref,
        submitted_by=submitted_by,
        submitted_by_role=submitted_by_role,
        content=content,
        content_hash=_digest(content),
    )
    run = runtime.start(event)
    packet = runtime.repository.get_review_packet(run.review_packet_id) if run.review_packet_id else None
    return {
        "enabled": True,
        "run_id": run.run_id,
        "review_packet_id": run.review_packet_id,
        "at_a_glance": packet.at_a_glance if packet else {},
    }


def ingest_request_content(data_source: str, paths: Optional[list[str]]) -> str:
    if paths:
        return f"Ingested {data_source} document path(s): " + ", ".join(paths)
    return f"Ingested {data_source} document source."


def _digest(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()[:16]
