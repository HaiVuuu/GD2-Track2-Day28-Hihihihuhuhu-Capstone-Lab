"""Shared JWT authentication and 2-layer RBAC utilities for vin-day28."""

from __future__ import annotations

import hmac
import os
import time
from dataclasses import dataclass
from typing import Iterable

import jwt
from jwt import InvalidTokenError

JWT_ISSUER = "vin-day28"
JWT_ALGORITHM = "HS256"

VALID_ROLES: frozenset[str] = frozenset({"viewer", "analyst", "admin", "research"})

# Role hierarchy for Qdrant min_role filtering (viewer < analyst < admin).
# `research` is a service role scoped to public/viewer policy documents.
ROLE_ALLOWED_MIN_ROLES: dict[str, list[str]] = {
    "viewer": ["viewer"],
    "research": ["viewer"],
    "analyst": ["viewer", "analyst"],
    "admin": ["viewer", "analyst", "admin"],
}

# Exact permission matrix from docs/API-SPEC.md
TOOL_ROLES: dict[str, frozenset[str]] = {
    "describe_dataset": frozenset({"viewer", "analyst", "admin", "research"}),
    "read_crm": frozenset({"viewer", "analyst", "admin"}),
    "read_erp": frozenset({"analyst", "admin"}),
    "query_gold": frozenset({"viewer", "analyst", "admin"}),
    "get_lineage": frozenset({"viewer", "analyst", "admin"}),
    "search_documents": frozenset({"viewer", "analyst", "admin", "research"}),
    "get_document": frozenset({"viewer", "analyst", "admin", "research"}),
    "create_credit_request": frozenset({"analyst", "admin"}),
    "run_python": frozenset({"viewer", "analyst", "admin"}),
    "ask_research_agent": frozenset({"analyst", "admin"}),
}

ALL_KNOWN_TOOLS: frozenset[str] = frozenset(TOOL_ROLES.keys())


class AuthError(Exception):
    """Raised when authentication fails (HTTP 401)."""


class ForbiddenError(Exception):
    """Raised when an authenticated principal lacks required role (HTTP 403)."""


@dataclass(frozen=True)
class Claims:
    sub: str
    role: str
    iat: int
    exp: int
    iss: str = JWT_ISSUER


def get_jwt_secret() -> str:
    secret = os.environ.get("JWT_SECRET", "")
    if not secret:
        raise RuntimeError("JWT_SECRET environment variable is not configured")
    return secret


def issue_token(
    sub: str,
    role: str,
    ttl: int = 3600,
    secret: str | None = None,
) -> str:
    """Issue an HS256 JWT with required vin-day28 claims."""
    if not sub or not isinstance(sub, str):
        raise ValueError("sub must be a non-empty string")
    if role not in VALID_ROLES:
        raise ValueError(f"Unsupported role: {role}")
    if ttl <= 0:
        raise ValueError("ttl must be positive")

    now = int(time.time())
    payload = {
        "iss": JWT_ISSUER,
        "sub": sub,
        "role": role,
        "iat": now,
        "exp": now + ttl,
    }
    key = secret if secret is not None else get_jwt_secret()
    return jwt.encode(payload, key, algorithm=JWT_ALGORITHM)


def verify_token(token: str, secret: str | None = None) -> Claims:
    """Verify HS256 JWT strictly (rejects 'none' alg, wrong issuer, missing claims, unknown role)."""
    if not token or not isinstance(token, str):
        raise AuthError("Missing token")

    key = secret if secret is not None else get_jwt_secret()
    try:
        header = jwt.get_unverified_header(token)
    except InvalidTokenError as exc:
        raise AuthError("Malformed JWT header") from exc

    if header.get("alg") != JWT_ALGORITHM:
        raise AuthError("Unsupported JWT algorithm")

    try:
        decoded = jwt.decode(
            token,
            key,
            algorithms=[JWT_ALGORITHM],
            issuer=JWT_ISSUER,
            options={"require": ["exp", "sub", "role", "iss"]},
        )
    except InvalidTokenError as exc:
        raise AuthError(f"Invalid token: {exc}") from exc

    sub = decoded.get("sub")
    role = decoded.get("role")
    iat = int(decoded.get("iat", 0))
    exp = int(decoded["exp"])

    if not isinstance(sub, str) or not sub.strip():
        raise AuthError("Invalid sub claim")
    if role not in VALID_ROLES:
        raise ForbiddenError(f"Unknown role: {role}")

    return Claims(sub=sub, role=role, iat=iat, exp=exp, iss=JWT_ISSUER)


def extract_bearer_token(auth_header: str | None) -> str:
    """Extract raw token from an Authorization: Bearer <token> header."""
    if not auth_header:
        raise AuthError("Missing Authorization header")
    parts = auth_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise AuthError("Invalid Authorization header format")
    return parts[1].strip()


def verify_auth_header(auth_header: str | None, secret: str | None = None) -> Claims:
    """Extract and verify JWT from an Authorization header."""
    return verify_token(extract_bearer_token(auth_header), secret=secret)


def constant_time_bearer_check(auth_header: str | None, expected_token: str) -> bool:
    """Validate a static bearer token using constant-time comparison."""
    if not expected_token:
        return False
    try:
        provided = extract_bearer_token(auth_header)
    except AuthError:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected_token.encode("utf-8"))


def check_tool_permission(role: str, tool_name: str) -> bool:
    """Return True if role is permitted to invoke tool_name."""
    allowed = TOOL_ROLES.get(tool_name)
    if allowed is None:
        return False
    return role in allowed


def require_tool_permission(claims: Claims, tool_name: str) -> None:
    """Raise ForbiddenError if claims.role is not permitted to call tool_name."""
    if not check_tool_permission(claims.role, tool_name):
        raise ForbiddenError(
            f"Role '{claims.role}' is not permitted to invoke tool '{tool_name}'"
        )


def allowed_min_roles(role: str) -> list[str]:
    """Return the list of document min_role values visible to the given role."""
    if role not in ROLE_ALLOWED_MIN_ROLES:
        raise ForbiddenError(f"Unknown role: {role}")
    return list(ROLE_ALLOWED_MIN_ROLES[role])


def require_any_role(claims: Claims, allowed: Iterable[str]) -> None:
    """Raise ForbiddenError if claims.role is not in allowed roles."""
    if claims.role not in set(allowed):
        raise ForbiddenError(
            f"Role '{claims.role}' is forbidden for this endpoint"
        )
