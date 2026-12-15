"""mcp-actions: Idempotent write MCP server for erp.credit_requests (analyst/admin only)."""

from __future__ import annotations

import hashlib
import os
import re
from typing import Any, Protocol

import psycopg
from psycopg.rows import dict_row

from services.common.auth import Claims
from services.common.mcp_http import MCPToolSpec, create_mcp_app

ACCOUNT_ID_RE = re.compile(r"^C-\d+$")
MAX_REQUESTED_VND = 5_000_000_000


def derive_request_id(idempotency_key: str) -> str:
    """Deterministically derive R-<digits> from idempotency_key."""
    digest = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()
    num = int(digest[:10], 16) % 9_000_000 + 1_000_000
    return f"R-{num}"


class ActionsBackend(Protocol):
    async def create_credit_request(
        self,
        *,
        account_id: str,
        requested_vnd: int,
        reason: str,
        idempotency_key: str,
    ) -> dict[str, Any]: ...


class LiveActionsBackend:
    """Production Postgres backend using agent_app role (SELECT crm.accounts, INSERT/SELECT erp.credit_requests)."""

    def __init__(self, db_url: str | None = None) -> None:
        self.db_url = db_url or os.environ.get("CAPSTONE_DB_URL", "")

    async def create_credit_request(
        self,
        *,
        account_id: str,
        requested_vnd: int,
        reason: str,
        idempotency_key: str,
    ) -> dict[str, Any]:
        request_id = derive_request_id(idempotency_key)
        async with await psycopg.AsyncConnection.connect(self.db_url, row_factory=dict_row) as conn:
            async with conn.cursor() as cur:
                # Verify account exists in CRM
                await cur.execute("SELECT id FROM crm.accounts WHERE id = %s", (account_id,))
                if await cur.fetchone() is None:
                    raise ValueError(f"Account '{account_id}' does not exist in CRM")

                # Idempotent insert
                await cur.execute(
                    """
                    INSERT INTO erp.credit_requests (id, account_id, requested_vnd, reason, status, idempotency_key, updated_at)
                    VALUES (%s, %s, %s, %s, 'submitted', %s, NOW())
                    ON CONFLICT (idempotency_key) DO NOTHING
                    RETURNING id, status
                    """,
                    (request_id, account_id, requested_vnd, reason, idempotency_key),
                )
                inserted = await cur.fetchone()
                if inserted is not None:
                    await conn.commit()
                    return {
                        "request_id": inserted["id"],
                        "status": inserted["status"],
                        "created": True,
                        "idempotent_replay": False,
                    }

                await cur.execute(
                    "SELECT id, status FROM erp.credit_requests WHERE idempotency_key = %s",
                    (idempotency_key,),
                )
                existing = await cur.fetchone()
                await conn.commit()
                if existing is None:
                    raise RuntimeError("Idempotency conflict detected but existing record not found")
                return {
                    "request_id": existing["id"],
                    "status": existing["status"],
                    "created": False,
                    "idempotent_replay": True,
                }


def create_app(backend: ActionsBackend | None = None) -> Any:
    store = backend or LiveActionsBackend()

    async def handle_create_credit_request(args: dict[str, Any], claims: Claims) -> dict[str, Any]:
        account_id = args.get("account_id")
        if not isinstance(account_id, str) or not ACCOUNT_ID_RE.match(account_id.strip()):
            raise ValueError("account_id must match format C-<digits>, e.g. C-1001")

        requested_vnd = args.get("requested_vnd")
        if isinstance(requested_vnd, bool) or not isinstance(requested_vnd, int):
            raise ValueError("requested_vnd must be a positive integer")
        if requested_vnd <= 0 or requested_vnd > MAX_REQUESTED_VND:
            raise ValueError(f"requested_vnd must be in range 1..{MAX_REQUESTED_VND}")

        reason = args.get("reason")
        if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 500:
            raise ValueError("reason must be a non-empty string (max 500 chars)")

        idempotency_key = args.get("idempotency_key")
        if not isinstance(idempotency_key, str) or not (8 <= len(idempotency_key.strip()) <= 80):
            raise ValueError("idempotency_key must be a string of length 8..80")

        return await store.create_credit_request(
            account_id=account_id.strip(),
            requested_vnd=requested_vnd,
            reason=reason.strip(),
            idempotency_key=idempotency_key.strip(),
        )

    tools = [
        MCPToolSpec(
            name="create_credit_request",
            description=(
                "Tạo yêu cầu nâng hạn mức tín dụng trong ERP (trạng thái 'submitted', idempotent theo idempotency_key). "
                "CHỈ gọi sau khi người dùng nêu rõ mã khách C-xxxx, số tiền (0 < requested_vnd <= 5.000.000.000), lý do và đã qua phê duyệt. "
                "Quyền: analyst, admin (viewer bị từ chối)."
            ),
            input_schema={
                "type": "object",
                "required": ["account_id", "requested_vnd", "reason", "idempotency_key"],
                "properties": {
                    "account_id": {"type": "string"},
                    "requested_vnd": {"type": "integer", "minimum": 1, "maximum": MAX_REQUESTED_VND},
                    "reason": {"type": "string", "minLength": 1, "maxLength": 500},
                    "idempotency_key": {"type": "string", "minLength": 8, "maxLength": 80},
                },
            },
            handler=handle_create_credit_request,
        ),
    ]

    return create_mcp_app("mcp-actions", tools)


app = create_app()
