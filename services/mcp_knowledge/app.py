"""mcp-knowledge: MCP server for policy search & retrieval via LiteLLM embeddings + Qdrant role-filtered queries."""

from __future__ import annotations

import os
import re
from typing import Any, Protocol

import httpx

from services.common.auth import Claims, allowed_min_roles
from services.common.mcp_http import MCPToolSpec, create_mcp_app

DOC_ID_RE = re.compile(r"^DOC-[A-Z0-9]+-\d+$")
ALLOWED_CATEGORIES = {"credit", "order", "data", "ops", "privacy", "agent", "vendor"}


class KnowledgeBackend(Protocol):
    async def search_documents(
        self,
        *,
        query: str,
        top_k: int,
        allowed_roles: list[str],
        category: str | None,
    ) -> list[dict[str, Any]]: ...

    async def get_document(
        self,
        *,
        doc_id: str,
        allowed_roles: list[str],
    ) -> dict[str, Any] | None: ...


class LiveKnowledgeBackend:
    """Production backend using LiteLLM /v1/embeddings (alias 'embed') and Qdrant HTTP API."""

    def __init__(
        self,
        litellm_url: str | None = None,
        litellm_api_key: str | None = None,
        qdrant_url: str | None = None,
        qdrant_api_key: str | None = None,
        collection: str = "docs",
    ) -> None:
        self.litellm_url = (litellm_url or os.environ.get("LITELLM_URL", "http://litellm:4000")).rstrip("/")
        self.litellm_api_key = litellm_api_key or os.environ.get("LITELLM_API_KEY") or os.environ.get("LITELLM_MASTER_KEY", "")
        self.qdrant_url = (qdrant_url or os.environ.get("QDRANT_URL", "http://qdrant:6333")).rstrip("/")
        self.qdrant_api_key = qdrant_api_key or os.environ.get("QDRANT_API_KEY", "")
        self.collection = collection

    def _qdrant_headers(self) -> dict[str, str]:
        return {"api-key": self.qdrant_api_key, "Content-Type": "application/json"}

    async def _embed(self, text: str) -> list[float]:
        headers = {"Authorization": f"Bearer {self.litellm_api_key}", "Content-Type": "application/json"}
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                f"{self.litellm_url}/v1/embeddings",
                headers=headers,
                json={"model": "embed", "input": [text]},
            )
            resp.raise_for_status()
            data = resp.json()
            return data["data"][0]["embedding"]

    async def search_documents(
        self,
        *,
        query: str,
        top_k: int,
        allowed_roles: list[str],
        category: str | None,
    ) -> list[dict[str, Any]]:
        vector = await self._embed(query)
        must_conditions: list[dict[str, Any]] = [
            {"key": "min_role", "match": {"any": allowed_roles}},
        ]
        if category:
            must_conditions.append({"key": "category", "match": {"value": category}})

        payload = {
            "query": vector,
            "limit": top_k,
            "with_payload": True,
            "filter": {"must": must_conditions},
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{self.qdrant_url}/collections/{self.collection}/points/query",
                headers=self._qdrant_headers(),
                json=payload,
            )
            resp.raise_for_status()
            body = resp.json()
            points = body.get("result", {}).get("points", []) if isinstance(body.get("result"), dict) else body.get("result", [])

        hits: list[dict[str, Any]] = []
        for p in points:
            pl = p.get("payload") or {}
            hits.append(
                {
                    "doc_id": pl.get("doc_id") or pl.get("id"),
                    "title": pl.get("title", ""),
                    "category": pl.get("category", ""),
                    "min_role": pl.get("min_role", "viewer"),
                    "content": pl.get("content", ""),
                    "score": round(float(p.get("score", 0.0)), 4),
                }
            )
        return hits

    async def get_document(
        self,
        *,
        doc_id: str,
        allowed_roles: list[str],
    ) -> dict[str, Any] | None:
        # Filter BOTH doc_id (or id) AND min_role inside Qdrant query
        payload = {
            "limit": 1,
            "with_payload": True,
            "with_vector": False,
            "filter": {
                "must": [
                    {"key": "min_role", "match": {"any": allowed_roles}},
                    {
                        "should": [
                            {"key": "doc_id", "match": {"value": doc_id}},
                            {"key": "id", "match": {"value": doc_id}},
                        ]
                    },
                ]
            },
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{self.qdrant_url}/collections/{self.collection}/points/scroll",
                headers=self._qdrant_headers(),
                json=payload,
            )
            resp.raise_for_status()
            points = resp.json().get("result", {}).get("points", [])
        if not points:
            return None
        pl = points[0].get("payload") or {}
        return {
            "doc_id": pl.get("doc_id") or pl.get("id") or doc_id,
            "title": pl.get("title", ""),
            "category": pl.get("category", ""),
            "min_role": pl.get("min_role", "viewer"),
            "content": pl.get("content", ""),
        }


def create_app(backend: KnowledgeBackend | None = None) -> Any:
    store = backend or LiveKnowledgeBackend()

    async def handle_search_documents(args: dict[str, Any], claims: Claims) -> dict[str, Any]:
        query = args.get("query")
        if not isinstance(query, str) or not query.strip():
            raise ValueError("query must be a non-empty string")
        top_k = args.get("top_k", 4)
        if not isinstance(top_k, int) or top_k < 1 or top_k > 20:
            raise ValueError("top_k must be an integer between 1 and 20")
        category = args.get("category")
        if category is not None and category not in ALLOWED_CATEGORIES:
            raise ValueError(f"category must be one of: {sorted(ALLOWED_CATEGORIES)}")

        roles_filter = allowed_min_roles(claims.role)
        hits = await store.search_documents(
            query=query.strip(),
            top_k=top_k,
            allowed_roles=roles_filter,
            category=category,
        )
        return {"query": query.strip(), "count": len(hits), "hits": hits}

    async def handle_get_document(args: dict[str, Any], claims: Claims) -> dict[str, Any]:
        doc_id = args.get("doc_id")
        if not isinstance(doc_id, str) or not DOC_ID_RE.match(doc_id.strip()):
            raise ValueError("doc_id must match format DOC-<GROUP>-<NN>, e.g. DOC-VENDOR-07")
        roles_filter = allowed_min_roles(claims.role)
        doc = await store.get_document(doc_id=doc_id.strip(), allowed_roles=roles_filter)
        if doc is None:
            return {"found": False, "doc_id": doc_id.strip(), "document": None}
        return {"found": True, "doc_id": doc_id.strip(), "document": doc}

    tools = [
        MCPToolSpec(
            name="search_documents",
            description=(
                "Tìm kiếm ngữ nghĩa trong kho tài liệu chính sách nội bộ (Qdrant, tự động lọc theo vai trò người dùng). "
                "Tham số: query (câu hỏi tiếng Việt), top_k (1-20, mặc định 4), category (tùy chọn). "
                "Quyền: viewer, analyst, admin, research."
            ),
            input_schema={
                "type": "object",
                "required": ["query"],
                "properties": {
                    "query": {"type": "string"},
                    "top_k": {"type": "integer", "minimum": 1, "maximum": 20, "default": 4},
                    "category": {"type": "string", "enum": sorted(ALLOWED_CATEGORIES)},
                },
            },
            handler=handle_search_documents,
        ),
        MCPToolSpec(
            name="get_document",
            description=(
                "Lấy nội dung chi tiết của một tài liệu chính sách theo mã doc_id (vd: DOC-VENDOR-07), "
                "có lọc theo vai trò người gọi trong Qdrant. Quyền: viewer, analyst, admin, research."
            ),
            input_schema={
                "type": "object",
                "required": ["doc_id"],
                "properties": {
                    "doc_id": {"type": "string"},
                },
            },
            handler=handle_get_document,
        ),
    ]

    return create_mcp_app("mcp-knowledge", tools)


app = create_app()
