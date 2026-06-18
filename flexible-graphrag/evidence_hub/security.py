"""Security helpers for evidence-hub routes and ingest logging."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import HTTPException, status


REVIEW_DECISION_ROLES = {"admin", "reviewer"}
SECRET_KEY_PARTS = {
    "access_key",
    "access_token",
    "api_key",
    "client_secret",
    "connection_string",
    "credential",
    "credentials",
    "developer_token",
    "password",
    "secret",
    "token",
}


def require_review_decision_role(user: Any) -> None:
    role = str(getattr(user, "role", "")).lower()
    if role not in REVIEW_DECISION_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Reviewer or admin role required",
        )


def redacted_ingest_payload(request: Any) -> Dict[str, Any]:
    if hasattr(request, "model_dump"):
        payload = request.model_dump()
    elif hasattr(request, "dict"):
        payload = request.dict()
    else:
        payload = dict(request)
    return _redact(payload)


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: ("[REDACTED]" if _is_secret_key(key) else _redact(item)) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


def _is_secret_key(key: str) -> bool:
    normalised = key.lower()
    return any(part in normalised for part in SECRET_KEY_PARTS)
