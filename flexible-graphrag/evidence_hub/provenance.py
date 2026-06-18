"""Provenance helpers for evidence-hub graph assertions."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Iterable, Optional


PROVENANCE_KEYS = (
    "source",
    "submitted_by",
    "submitted_by_role",
    "received_at",
    "origin_ref",
    "confidence",
    "citation",
    "semantic_state",
    "accepted",
    "confirmed_by",
    "confirmed_at",
)


def utc_now_iso() -> str:
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def provenance_metadata(
    *,
    source: str,
    submitted_by: str,
    submitted_by_role: Optional[str] = None,
    received_at: Optional[str] = None,
    origin_ref: Optional[str] = None,
    confidence: Optional[float] = None,
    citation: Optional[str] = None,
    semantic_state: str = "proposed",
) -> Dict[str, Any]:
    metadata: Dict[str, Any] = {
        "source": source,
        "submitted_by": submitted_by,
        "received_at": received_at or utc_now_iso(),
        "origin_ref": origin_ref or source,
        "semantic_state": semantic_state,
        "accepted": semantic_state == "accepted",
    }
    if submitted_by_role:
        metadata["submitted_by_role"] = submitted_by_role
    if confidence is not None:
        metadata["confidence"] = float(confidence)
    if citation:
        metadata["citation"] = citation
    return metadata


def crystallise(
    metadata: Dict[str, Any],
    *,
    confirmed_by: str,
    confirmed_at: Optional[str] = None,
) -> Dict[str, Any]:
    updated = dict(metadata)
    updated["semantic_state"] = "accepted"
    updated["accepted"] = True
    updated["confirmed_by"] = confirmed_by
    updated["confirmed_at"] = confirmed_at or utc_now_iso()
    return updated


def apply_provenance(item: Any, metadata: Dict[str, Any]) -> None:
    payload = {key: value for key, value in metadata.items() if key in PROVENANCE_KEYS}
    if hasattr(item, "properties"):
        if item.properties is None:
            item.properties = {}
        item.properties.update(payload)
    if hasattr(item, "metadata"):
        if item.metadata is None:
            item.metadata = {}
        item.metadata.update(payload)


def apply_provenance_to_many(items: Iterable[Any], metadata: Dict[str, Any]) -> None:
    for item in items:
        apply_provenance(item, metadata)
