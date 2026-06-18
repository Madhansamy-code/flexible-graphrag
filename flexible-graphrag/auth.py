"""Lightweight user and role authentication for the FastAPI backend."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, Optional

from fastapi import Header, HTTPException, status
from pydantic import BaseModel


VALID_ROLES = {"admin", "analyst", "sme_contributor", "reviewer"}


class LoginRequest(BaseModel):
    user_id: str
    role: str = "analyst"
    token: Optional[str] = None


class AuthenticatedUser(BaseModel):
    user_id: str
    role: str
    auth_mode: str


@dataclass(frozen=True)
class _ConfiguredUser:
    user_id: str
    role: str


class AuthManager:
    """Authenticate configured bearer tokens or trusted local user headers.

    The default mode is intentionally lightweight for local/product v1 usage:
    unauthenticated mutation requests are rejected, while the React app can
    declare a user id and role through local login. Production deployments can
    set AUTH_USERS_JSON and disable local/trusted-header modes.
    """

    def __init__(self, settings: Any):
        self.settings = settings
        self._token_users = self._parse_token_users(
            getattr(settings, "auth_users_json", None)
        )

    def status(self) -> Dict[str, Any]:
        return {
            "auth_enabled": bool(getattr(self.settings, "auth_enabled", True)),
            "local_login_enabled": bool(
                getattr(self.settings, "auth_allow_local_login", True)
            ),
            "trusted_headers_enabled": bool(
                getattr(self.settings, "auth_allow_trusted_headers", True)
            ),
            "roles": sorted(VALID_ROLES),
        }

    def login(self, request: LoginRequest) -> AuthenticatedUser:
        if not getattr(self.settings, "auth_enabled", True):
            return AuthenticatedUser(
                user_id=request.user_id or "anonymous",
                role=self._normalise_role(request.role),
                auth_mode="disabled",
            )

        if request.token:
            return self._authenticate_bearer(request.token)

        if not getattr(self.settings, "auth_allow_local_login", True):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Local login is disabled",
            )

        user_id = request.user_id.strip()
        if not user_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="user_id is required",
            )

        return AuthenticatedUser(
            user_id=user_id,
            role=self._normalise_role(request.role),
            auth_mode="local",
        )

    def require_user(
        self,
        authorization: Optional[str] = Header(default=None),
        x_fgr_user_id: Optional[str] = Header(default=None),
        x_fgr_user_role: Optional[str] = Header(default=None),
    ) -> AuthenticatedUser:
        if not getattr(self.settings, "auth_enabled", True):
            return AuthenticatedUser(
                user_id=x_fgr_user_id or "anonymous",
                role=self._normalise_role(x_fgr_user_role or "admin"),
                auth_mode="disabled",
            )

        token = self._bearer_token(authorization)
        if token:
            return self._authenticate_bearer(token)

        if getattr(self.settings, "auth_allow_trusted_headers", True):
            if x_fgr_user_id:
                return AuthenticatedUser(
                    user_id=x_fgr_user_id.strip(),
                    role=self._normalise_role(x_fgr_user_role or "analyst"),
                    auth_mode="trusted_header",
                )

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    def optional_user(
        self,
        authorization: Optional[str] = Header(default=None),
        x_fgr_user_id: Optional[str] = Header(default=None),
        x_fgr_user_role: Optional[str] = Header(default=None),
    ) -> Optional[AuthenticatedUser]:
        try:
            return self.require_user(authorization, x_fgr_user_id, x_fgr_user_role)
        except HTTPException:
            return None

    @staticmethod
    def _normalise_role(role: Optional[str]) -> str:
        candidate = (role or "analyst").strip().lower()
        if candidate not in VALID_ROLES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported role: {role}",
            )
        return candidate

    @staticmethod
    def _bearer_token(authorization: Optional[str]) -> Optional[str]:
        if not authorization:
            return None
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Bearer token required",
            )
        return token.strip()

    @classmethod
    def _parse_token_users(cls, raw: Optional[str]) -> Dict[str, _ConfiguredUser]:
        if not raw:
            return {}
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("AUTH_USERS_JSON must be valid JSON") from exc

        users: Dict[str, _ConfiguredUser] = {}
        for item in payload if isinstance(payload, list) else []:
            token = str(item.get("token", "")).strip()
            user_id = str(item.get("user_id", "")).strip()
            role = cls._normalise_role(item.get("role", "analyst"))
            if token and user_id:
                users[token] = _ConfiguredUser(user_id=user_id, role=role)
        return users

    def _authenticate_bearer(self, token: str) -> AuthenticatedUser:
        user = self._token_users.get(token)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid authentication token",
            )
        return AuthenticatedUser(
            user_id=user.user_id,
            role=user.role,
            auth_mode="bearer",
        )
