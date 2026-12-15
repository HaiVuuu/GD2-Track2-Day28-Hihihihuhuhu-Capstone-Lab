"""W3C traceparent generation and secret-safe Langfuse tracing helpers."""

from __future__ import annotations

import logging
import os
import re
import secrets
from contextlib import contextmanager
from typing import Any, Iterator

logger = logging.getLogger(__name__)

_SECRET_PATTERN = re.compile(
    r"(sk-[A-Za-z0-9_\-]{10,}|Bearer\s+[A-Za-z0-9._\-]{10,}|"
    r"(?:password|secret|api_key|token)\s*[=:]\s*['\"]?[^\s'\",;}]+)",
    re.IGNORECASE,
)


def redact_secrets(value: Any) -> Any:
    """Recursively redact secrets/tokens before logging or sending traces."""
    if isinstance(value, str):
        return _SECRET_PATTERN.sub("[REDACTED]", value)
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for k, v in value.items():
            key_lower = str(k).lower()
            if any(s in key_lower for s in ("password", "secret", "token", "authorization", "api_key")):
                sanitized[k] = "[REDACTED]"
            else:
                sanitized[k] = redact_secrets(v)
        return sanitized
    if isinstance(value, list):
        return [redact_secrets(item) for item in value]
    return value


def new_traceparent() -> tuple[str, str]:
    """Return (trace_id, w3c_traceparent) for cross-service correlation."""
    trace_id = secrets.token_hex(16)
    span_id = secrets.token_hex(8)
    return trace_id, f"00-{trace_id}-{span_id}-01"


class SafeLangfuseClient:
    """Thin wrapper around Langfuse SDK that never crashes or leaks secrets."""

    def __init__(self) -> None:
        self._client = None
        host = os.environ.get("LANGFUSE_HOST") or os.environ.get("LANGFUSE_BASE_URL")
        public_key = os.environ.get("LANGFUSE_PUBLIC_KEY")
        secret_key = os.environ.get("LANGFUSE_SECRET_KEY")
        if host and public_key and secret_key:
            try:
                from langfuse import Langfuse  # type: ignore

                self._client = Langfuse(
                    public_key=public_key,
                    secret_key=secret_key,
                    host=host,
                )
            except Exception as exc:
                logger.warning("Langfuse initialization skipped: %s", exc)

    @property
    def enabled(self) -> bool:
        return self._client is not None

    def start_chat_trace(
        self,
        *,
        trace_id: str,
        session_id: str,
        user_id: str,
        message: str,
        metadata: dict[str, Any] | None = None,
    ) -> Any:
        if not self._client:
            return None
        try:
            return self._client.trace(
                id=trace_id,
                name="agent-chat",
                session_id=session_id,
                user_id=user_id,
                input=redact_secrets({"message": message}),
                metadata=redact_secrets(metadata or {}),
            )
        except Exception as exc:
            logger.debug("Langfuse start_chat_trace failed: %s", exc)
            return None

    @contextmanager
    def tool_span(
        self,
        trace: Any,
        *,
        tool_name: str,
        args: dict[str, Any],
    ) -> Iterator[dict[str, Any]]:
        result_holder: dict[str, Any] = {}
        span = None
        if trace is not None:
            try:
                span = trace.span(
                    name=f"tool:{tool_name}",
                    input=redact_secrets(args),
                )
            except Exception:
                span = None
        try:
            yield result_holder
        finally:
            if span is not None:
                try:
                    span.end(output=redact_secrets(result_holder.get("output")))
                except Exception:
                    pass

    def finish_chat_trace(self, trace: Any, *, output: dict[str, Any]) -> None:
        if trace is not None:
            try:
                trace.update(output=redact_secrets(output))
            except Exception:
                pass
        if self._client is not None:
            try:
                self._client.flush()
            except Exception:
                pass
