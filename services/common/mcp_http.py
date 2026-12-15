"""Reusable Streamable HTTP MCP server factory (JSON-RPC 2.0 on /mcp) with 2nd-layer JWT RBAC."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from services.common.auth import (
    AuthError,
    Claims,
    ForbiddenError,
    require_tool_permission,
    verify_auth_header,
)
from services.common.metrics import (
    AGENT_TOOL_DENIED_TOTAL,
    MCP_TOOL_CALLS_TOTAL,
    render_metrics,
)

logger = logging.getLogger(__name__)

MCP_PROTOCOL_VERSION = "2025-03-26"


@dataclass
class MCPToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[[dict[str, Any], Claims], Awaitable[Any]]


def _extract_mcp_auth_header(request: Request, server_name: str) -> str | None:
    """Read JWT from Authorization or LiteLLM forwarded x-mcp-<server>-authorization header."""
    auth = request.headers.get("authorization")
    if auth:
        return auth
    # LiteLLM /mcp forwards per-server JWT headers such as x-mcp-mcp_data-authorization
    normalized = server_name.replace("-", "_")
    for candidate in (
        f"x-mcp-{server_name}-authorization",
        f"x-mcp-{normalized}-authorization",
    ):
        val = request.headers.get(candidate)
        if val:
            return val
    return None


def _jsonrpc_result(req_id: Any, result: Any) -> JSONResponse:
    return JSONResponse(jsonable_encoder({"jsonrpc": "2.0", "id": req_id, "result": result}))


def _jsonrpc_error(req_id: Any, code: int, message: str, status_code: int = 200) -> JSONResponse:
    return JSONResponse(
        {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}},
        status_code=status_code,
    )


def create_mcp_app(server_name: str, tools: list[MCPToolSpec]) -> FastAPI:
    """Create a FastAPI app implementing MCP Streamable HTTP on /mcp with /health and /metrics."""
    app = FastAPI(title=server_name)
    tool_map: dict[str, MCPToolSpec] = {t.name: t for t in tools}

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": server_name}

    @app.get("/metrics")
    async def metrics() -> Response:
        payload, content_type = render_metrics()
        return Response(content=payload, media_type=content_type)

    @app.post("/mcp")
    async def mcp_endpoint(request: Request) -> Response:
        try:
            body = await request.json()
        except Exception:
            return _jsonrpc_error(None, -32700, "Parse error", status_code=400)

        if not isinstance(body, dict) or body.get("jsonrpc") != "2.0":
            return _jsonrpc_error(body.get("id") if isinstance(body, dict) else None, -32600, "Invalid Request", status_code=400)

        req_id = body.get("id")
        method = body.get("method", "")
        params = body.get("params") or {}

        if method == "initialize":
            return _jsonrpc_result(
                req_id,
                {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": server_name, "version": "1.0.0"},
                },
            )

        if method in ("notifications/initialized", "ping"):
            if req_id is None:
                return Response(status_code=202)
            return _jsonrpc_result(req_id, {})

        if method == "tools/list":
            # Verify JWT if provided; allow tools/list with valid JWT or gateway discovery
            auth_header = _extract_mcp_auth_header(request, server_name)
            claims: Claims | None = None
            if auth_header:
                try:
                    claims = verify_auth_header(auth_header)
                except (AuthError, ForbiddenError) as exc:
                    return _jsonrpc_error(req_id, -32001, str(exc), status_code=401)
            listed = [
                {
                    "name": t.name,
                    "description": t.description,
                    "inputSchema": t.input_schema,
                }
                for t in tools
            ]
            return _jsonrpc_result(req_id, {"tools": listed})

        if method == "tools/call":
            tool_name = params.get("name")
            arguments = params.get("arguments") or {}
            if not isinstance(arguments, dict):
                return _jsonrpc_error(req_id, -32602, "Tool arguments must be an object")

            spec = tool_map.get(tool_name)
            if spec is None:
                return _jsonrpc_error(req_id, -32601, f"Unknown tool: {tool_name}")

            # 2nd-layer authentication & RBAC check (never trust caller/backend)
            auth_header = _extract_mcp_auth_header(request, server_name)
            try:
                claims = verify_auth_header(auth_header)
            except AuthError as exc:
                MCP_TOOL_CALLS_TOTAL.labels(server=server_name, tool=tool_name, outcome="unauthenticated").inc()
                return _jsonrpc_error(req_id, -32001, f"Unauthorized: {exc}", status_code=401)
            except ForbiddenError as exc:
                MCP_TOOL_CALLS_TOTAL.labels(server=server_name, tool=tool_name, outcome="denied").inc()
                AGENT_TOOL_DENIED_TOTAL.labels(tool=tool_name, role="unknown").inc()
                return _jsonrpc_error(req_id, -32003, f"Forbidden: {exc}", status_code=403)

            try:
                require_tool_permission(claims, tool_name)
            except ForbiddenError as exc:
                MCP_TOOL_CALLS_TOTAL.labels(server=server_name, tool=tool_name, outcome="denied").inc()
                AGENT_TOOL_DENIED_TOTAL.labels(tool=tool_name, role=claims.role).inc()
                return _jsonrpc_error(req_id, -32003, f"Forbidden: {exc}", status_code=403)

            try:
                data = await spec.handler(arguments, claims)
                MCP_TOOL_CALLS_TOTAL.labels(server=server_name, tool=tool_name, outcome="ok").inc()
                return _jsonrpc_result(
                    req_id,
                    {
                        "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, default=str)}],
                        "structuredContent": data,
                        "isError": False,
                    },
                )
            except ValueError as exc:
                MCP_TOOL_CALLS_TOTAL.labels(server=server_name, tool=tool_name, outcome="invalid_args").inc()
                return _jsonrpc_result(
                    req_id,
                    {
                        "content": [{"type": "text", "text": json.dumps({"error": str(exc)}, ensure_ascii=False)}],
                        "isError": True,
                    },
                )
            except Exception as exc:
                logger.exception("MCP tool %s failed", tool_name)
                MCP_TOOL_CALLS_TOTAL.labels(server=server_name, tool=tool_name, outcome="error").inc()
                return _jsonrpc_result(
                    req_id,
                    {
                        "content": [{"type": "text", "text": json.dumps({"error": f"Tool execution error: {exc}"}, ensure_ascii=False)}],
                        "isError": True,
                    },
                )

        return _jsonrpc_error(req_id, -32601, f"Method not found: {method}")

    return app
