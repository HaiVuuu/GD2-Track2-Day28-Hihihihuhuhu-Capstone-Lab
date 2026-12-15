"""mcp-data: Read-only MCP server for CRM, ERP, Gold Lakehouse views, and OpenLineage."""

from __future__ import annotations

import os
import re
from typing import Any, Protocol

import httpx
import psycopg
from psycopg.rows import dict_row

from services.common.auth import Claims
from services.common.mcp_http import MCPToolSpec, create_mcp_app

ACCOUNT_ID_RE = re.compile(r"^C-\d+$")
ALLOWED_ERP_KINDS = {"orders", "credit_requests"}
ALLOWED_GOLD_VIEWS = {"account_facts", "region_summary"}

DATASET_CATALOG: dict[str, dict[str, Any]] = {
    "crm.accounts": {
        "layer": "source",
        "description": "Danh sách khách hàng doanh nghiệp (CRM)",
        "columns": ["id", "display_name", "region", "segment", "status", "credit_vnd", "updated_at"],
        "roles": ["viewer", "analyst", "admin"],
    },
    "erp.orders": {
        "layer": "source",
        "description": "Đơn hàng của khách hàng trong ERP (chỉ analyst/admin)",
        "columns": ["id", "account_id", "amount_vnd", "status", "updated_at"],
        "roles": ["analyst", "admin"],
    },
    "erp.credit_requests": {
        "layer": "source",
        "description": "Yêu cầu nâng hạn mức tín dụng trong ERP (chỉ analyst/admin)",
        "columns": ["id", "account_id", "requested_vnd", "reason", "status", "idempotency_key", "updated_at"],
        "roles": ["analyst", "admin"],
    },
    "gold.account_facts": {
        "layer": "gold",
        "description": "Tổng hợp theo khách hàng từ Lakehouse Gold: hạn mức, số đơn xác nhận, tổng doanh thu xác nhận, số yêu cầu mở",
        "columns": ["account_id", "display_name", "region", "segment", "credit_vnd", "confirmed_orders", "confirmed_total_vnd", "open_requests", "gold_version"],
        "roles": ["viewer", "analyst", "admin"],
    },
    "gold.region_summary": {
        "layer": "gold",
        "description": "Tổng hợp doanh thu và số khách hàng theo khu vực từ Lakehouse Gold",
        "columns": ["region", "account_count", "confirmed_total_vnd", "total_credit_vnd", "gold_version"],
        "roles": ["viewer", "analyst", "admin"],
    },
}


class DataBackend(Protocol):
    async def read_crm(
        self,
        *,
        account_id: str | None,
        region: str | None,
        segment: str | None,
        limit: int,
    ) -> list[dict[str, Any]]: ...

    async def read_erp(
        self,
        *,
        account_id: str | None,
        kind: str,
        status: str | None,
        limit: int,
    ) -> list[dict[str, Any]]: ...

    async def query_gold(
        self,
        *,
        view: str,
        account_id: str | None,
    ) -> dict[str, Any]: ...

    async def get_lineage(self, *, limit: int) -> dict[str, Any]: ...


class LiveDataBackend:
    """Production backend backed by Postgres (agent_app) and pipeline HTTP API."""

    def __init__(
        self,
        db_url: str | None = None,
        pipeline_url: str | None = None,
        pipeline_token: str | None = None,
    ) -> None:
        self.db_url = db_url or os.environ.get("CAPSTONE_DB_URL", "")
        self.pipeline_url = (pipeline_url or os.environ.get("PIPELINE_URL", "http://pipeline:8000")).rstrip("/")
        self.pipeline_token = pipeline_token or os.environ.get("PIPELINE_TOKEN", "")

    def _pipeline_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.pipeline_token}"}

    async def read_crm(
        self,
        *,
        account_id: str | None,
        region: str | None,
        segment: str | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if account_id:
            clauses.append("id = %s")
            params.append(account_id)
        if region:
            clauses.append("region = %s")
            params.append(region)
        if segment:
            clauses.append("segment = %s")
            params.append(segment)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = (
            "SELECT id, display_name, region, segment, status, credit_vnd, updated_at "
            f"FROM crm.accounts {where_sql} ORDER BY id LIMIT %s"
        )
        params.append(limit)
        async with await psycopg.AsyncConnection.connect(self.db_url, row_factory=dict_row) as conn:
            async with conn.cursor() as cur:
                await cur.execute(sql, params)
                return list(await cur.fetchall())

    async def read_erp(
        self,
        *,
        account_id: str | None,
        kind: str,
        status: str | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        table = "erp.orders" if kind == "orders" else "erp.credit_requests"
        cols = (
            "id, account_id, amount_vnd, status, updated_at"
            if kind == "orders"
            else "id, account_id, requested_vnd, reason, status, idempotency_key, updated_at"
        )
        clauses: list[str] = []
        params: list[Any] = []
        if account_id:
            clauses.append("account_id = %s")
            params.append(account_id)
        if status:
            clauses.append("status = %s")
            params.append(status)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT {cols} FROM {table} {where_sql} ORDER BY updated_at DESC, id DESC LIMIT %s"
        params.append(limit)
        async with await psycopg.AsyncConnection.connect(self.db_url, row_factory=dict_row) as conn:
            async with conn.cursor() as cur:
                await cur.execute(sql, params)
                return list(await cur.fetchall())

    async def query_gold(
        self,
        *,
        view: str,
        account_id: str | None,
    ) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=15.0) as client:
            pub_resp = await client.get(f"{self.pipeline_url}/publication", headers=self._pipeline_headers())
            pub_resp.raise_for_status()
            publication = pub_resp.json()
            gold_version = publication.get("gold_version", publication.get("version"))

            if view == "account_facts":
                if not account_id:
                    raise ValueError("account_id is required when view='account_facts'")
                resp = await client.get(
                    f"{self.pipeline_url}/facts/{account_id}",
                    headers=self._pipeline_headers(),
                )
                if resp.status_code == 404:
                    return {"view": view, "gold_version": gold_version, "found": False, "data": None}
                resp.raise_for_status()
                payload = resp.json()
                return {
                    "view": view,
                    "gold_version": payload.get("gold_version", gold_version),
                    "found": True,
                    "data": payload,
                }

            resp = await client.get(
                f"{self.pipeline_url}/gold/region_summary",
                headers=self._pipeline_headers(),
            )
            resp.raise_for_status()
            payload = resp.json()
            rows = payload.get("rows", payload) if isinstance(payload, dict) else payload
            return {
                "view": view,
                "gold_version": payload.get("gold_version", gold_version) if isinstance(payload, dict) else gold_version,
                "rows": rows,
            }

    async def get_lineage(self, *, limit: int) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                f"{self.pipeline_url}/lineage/events",
                params={"limit": limit},
                headers=self._pipeline_headers(),
            )
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data, list):
                return {"events": data, "count": len(data)}
            return data


def _validate_limit(value: Any, default: int = 20, maximum: int = 100) -> int:
    if value is None:
        return default
    if not isinstance(value, int) or value < 1 or value > maximum:
        raise ValueError(f"limit must be an integer between 1 and {maximum}")
    return value


def create_app(backend: DataBackend | None = None) -> Any:
    store = backend or LiveDataBackend()

    async def handle_describe_dataset(args: dict[str, Any], claims: Claims) -> dict[str, Any]:
        name = args.get("name")
        if name:
            if name not in DATASET_CATALOG:
                raise ValueError(f"Unknown dataset '{name}'. Available: {sorted(DATASET_CATALOG.keys())}")
            return {"dataset": name, "metadata": DATASET_CATALOG[name]}
        return {"datasets": DATASET_CATALOG}

    async def handle_read_crm(args: dict[str, Any], claims: Claims) -> dict[str, Any]:
        account_id = args.get("account_id")
        if account_id is not None and not ACCOUNT_ID_RE.match(str(account_id)):
            raise ValueError("account_id must match format C-<digits>, e.g. C-1001")
        region = args.get("region")
        segment = args.get("segment")
        if segment is not None and segment not in {"sme", "mid", "enterprise"}:
            raise ValueError("segment must be one of: sme, mid, enterprise")
        limit = _validate_limit(args.get("limit"), default=20, maximum=100)
        rows = await store.read_crm(account_id=account_id, region=region, segment=segment, limit=limit)
        return {"count": len(rows), "rows": rows}

    async def handle_read_erp(args: dict[str, Any], claims: Claims) -> dict[str, Any]:
        account_id = args.get("account_id")
        if account_id is not None and not ACCOUNT_ID_RE.match(str(account_id)):
            raise ValueError("account_id must match format C-<digits>, e.g. C-1001")
        kind = args.get("kind", "orders")
        if kind not in ALLOWED_ERP_KINDS:
            raise ValueError("kind must be 'orders' or 'credit_requests'")
        status = args.get("status")
        limit = _validate_limit(args.get("limit"), default=20, maximum=100)
        rows = await store.read_erp(account_id=account_id, kind=kind, status=status, limit=limit)
        return {"kind": kind, "count": len(rows), "rows": rows}

    async def handle_query_gold(args: dict[str, Any], claims: Claims) -> dict[str, Any]:
        view = args.get("view", "account_facts")
        if view not in ALLOWED_GOLD_VIEWS:
            raise ValueError("view must be 'account_facts' or 'region_summary'")
        account_id = args.get("account_id")
        if account_id is not None and not ACCOUNT_ID_RE.match(str(account_id)):
            raise ValueError("account_id must match format C-<digits>, e.g. C-1001")
        return await store.query_gold(view=view, account_id=account_id)

    async def handle_get_lineage(args: dict[str, Any], claims: Claims) -> dict[str, Any]:
        limit = _validate_limit(args.get("limit"), default=10, maximum=50)
        return await store.get_lineage(limit=limit)

    tools = [
        MCPToolSpec(
            name="describe_dataset",
            description=(
                "Mô tả danh mục bảng dữ liệu CRM, ERP và Lakehouse Gold cùng cột và quyền truy cập. "
                "Dùng khi cần biết cấu trúc dữ liệu. Quyền: viewer, analyst, admin, research."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Tên bảng tùy chọn (vd: crm.accounts, gold.account_facts)."}
                },
            },
            handler=handle_describe_dataset,
        ),
        MCPToolSpec(
            name="read_crm",
            description=(
                "Đọc thông tin khách hàng từ CRM (tên, vùng, phân khúc, trạng thái, hạn mức tín dụng credit_vnd). "
                "Tham số: account_id (C-xxxx), region, segment (sme|mid|enterprise), limit (1-100). Quyền: viewer, analyst, admin."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "account_id": {"type": "string"},
                    "region": {"type": "string"},
                    "segment": {"type": "string", "enum": ["sme", "mid", "enterprise"]},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
                },
            },
            handler=handle_read_crm,
        ),
        MCPToolSpec(
            name="read_erp",
            description=(
                "Đọc dữ liệu ERP gồm đơn hàng (kind='orders') hoặc yêu cầu hạn mức (kind='credit_requests'). "
                "CHỈ dành cho vai trò analyst và admin (viewer bị từ chối). Tham số: account_id, kind, status, limit."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "account_id": {"type": "string"},
                    "kind": {"type": "string", "enum": ["orders", "credit_requests"], "default": "orders"},
                    "status": {"type": "string"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
                },
            },
            handler=handle_read_erp,
        ),
        MCPToolSpec(
            name="query_gold",
            description=(
                "Truy vấn tầng Lakehouse Gold (account_facts theo account_id hoặc region_summary). "
                "Luôn trả về gold_version kèm doanh thu xác nhận (confirmed_total_vnd). Quyền: viewer, analyst, admin."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "view": {"type": "string", "enum": ["account_facts", "region_summary"], "default": "account_facts"},
                    "account_id": {"type": "string"},
                },
            },
            handler=handle_query_gold,
        ),
        MCPToolSpec(
            name="get_lineage",
            description=(
                "Đọc lịch sử OpenLineage (START/COMPLETE/FAIL, rowCount, phiên bản) của pipeline Lakehouse. "
                "Tham số: limit (1-50). Quyền: viewer, analyst, admin."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
                },
            },
            handler=handle_get_lineage,
        ),
    ]

    return create_mcp_app("mcp-data", tools)


app = create_app()
