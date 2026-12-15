"""HTTP clients for MCP servers (via LiteLLM /mcp or direct), sandbox-runner, and A2A research-agent."""

from __future__ import annotations

import json
import os
import time
import uuid
from typing import Any, Protocol

import httpx

MCP_TOOL_SERVER_MAP: dict[str, str] = {
    "describe_dataset": "mcp-data",
    "read_crm": "mcp-data",
    "read_erp": "mcp-data",
    "query_gold": "mcp-data",
    "get_lineage": "mcp-data",
    "search_documents": "mcp-knowledge",
    "get_document": "mcp-knowledge",
    "create_credit_request": "mcp-actions",
}


def normalize_tool_name(name: str) -> str:
    """Normalize prefixed gateway tool names like 'mcp_data-read_crm' to short name 'read_crm'."""
    if not name:
        return name
    for prefix in ("mcp_data-", "mcp-data-", "mcp_knowledge-", "mcp-knowledge-", "mcp_actions-", "mcp-actions-"):
        if name.startswith(prefix):
            return name[len(prefix) :]
    if "__" in name:
        return name.split("__", 1)[1]
    return name


class ToolGateway(Protocol):
    async def call_mcp_tool(
        self,
        tool_name: str,
        args: dict[str, Any],
        *,
        user_jwt: str,
        traceparent: str | None = None,
    ) -> Any: ...

    async def run_sandbox(self, code: str) -> dict[str, Any]: ...
    async def probe_sandbox(self) -> dict[str, str]: ...
    async def ask_research_agent(self, question: str) -> dict[str, Any]: ...


class LiveToolGateway:
    """Production tool gateway calling MCP servers, sandbox-runner, and research-agent."""

    def __init__(self) -> None:
        self.litellm_mcp_url = os.environ.get("LITELLM_MCP_URL", "").rstrip("/")
        self.litellm_api_key = (
            os.environ.get("AGENT_LITELLM_KEY")
            or os.environ.get("LITELLM_API_KEY")
            or os.environ.get("LITELLM_MASTER_KEY", "")
        )
        self.server_urls = {
            "mcp-data": os.environ.get("MCP_DATA_URL", "http://mcp-data:8000/mcp"),
            "mcp-knowledge": os.environ.get("MCP_KNOWLEDGE_URL", "http://mcp-knowledge:8000/mcp"),
            "mcp-actions": os.environ.get("MCP_ACTIONS_URL", "http://mcp-actions:8000/mcp"),
        }
        self.sandbox_url = os.environ.get("SANDBOX_URL", "http://sandbox-runner:8000").rstrip("/")
        self.sandbox_token = os.environ.get("SANDBOX_TOKEN", "")
        self.research_url = os.environ.get("RESEARCH_AGENT_URL", "http://research-agent:8000").rstrip("/")
        self.a2a_token = os.environ.get("A2A_TOKEN", "")
        # Cache tool discovery per role for 5 minutes (as specified in pseudocode/03-auth-mcp.md)
        self._tool_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._cache_ttl = 300.0

    async def list_mcp_tools(self, role: str, user_jwt: str) -> list[dict[str, Any]]:
        now = time.monotonic()
        cached = self._tool_cache.get(role)
        if cached and (now - cached[0]) < self._cache_ttl:
            return cached[1]

        discovered: list[dict[str, Any]] = []
        headers = {"Authorization": f"Bearer {user_jwt}", "Content-Type": "application/json"}
        payload = {"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "tools/list", "params": {}}

        async with httpx.AsyncClient(timeout=15.0) as client:
            if self.litellm_mcp_url:
                gw_headers = {
                    "x-litellm-api-key": f"Bearer {self.litellm_api_key}",
                    "x-mcp-mcp_data-authorization": f"Bearer {user_jwt}",
                    "x-mcp-mcp_knowledge-authorization": f"Bearer {user_jwt}",
                    "x-mcp-mcp_actions-authorization": f"Bearer {user_jwt}",
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                }
                resp = await client.post(self.litellm_mcp_url, headers=gw_headers, json=payload)
                resp.raise_for_status()
                body = self._decode_mcp_response(resp)
                if "error" in body:
                    raise RuntimeError("MCP gateway discovery failed")
                discovered.extend(body.get("result", {}).get("tools", []))
            else:
                for url in self.server_urls.values():
                    try:
                        resp = await client.post(url, headers=headers, json=payload)
                        resp.raise_for_status()
                        tools = resp.json().get("result", {}).get("tools", [])
                        discovered.extend(tools)
                    except Exception:
                        continue

        self._tool_cache[role] = (now, discovered)
        return discovered

    async def call_mcp_tool(
        self,
        tool_name: str,
        args: dict[str, Any],
        *,
        user_jwt: str,
        traceparent: str | None = None,
    ) -> Any:
        short_name = normalize_tool_name(tool_name)
        server_name = MCP_TOOL_SERVER_MAP.get(short_name)
        if not server_name:
            raise KeyError(f"Unknown MCP tool: {tool_name}")

        payload = {
            "jsonrpc": "2.0",
            "id": str(uuid.uuid4()),
            "method": "tools/call",
            "params": {"name": short_name, "arguments": args},
        }
        headers = {
            "Authorization": f"Bearer {user_jwt}",
            "Content-Type": "application/json",
        }
        if traceparent:
            headers["traceparent"] = traceparent

        target_url = self.server_urls[server_name]
        if self.litellm_mcp_url:
            # Prefer LiteLLM /mcp if configured, forwarding user JWT for 2nd-layer verification
            normalized_srv = server_name.replace("-", "_")
            gw_headers = {
                "x-litellm-api-key": f"Bearer {self.litellm_api_key}",
                f"x-mcp-{normalized_srv}-authorization": f"Bearer {user_jwt}",
                f"x-mcp-{server_name}-authorization": f"Bearer {user_jwt}",
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            }
            if traceparent:
                gw_headers["x-day28-agent-trace-id"] = traceparent.split("-")[1]
            # Gateway namespaces tool names. Fail visibly when configured so a
            # broken gateway cannot be hidden by an unobserved direct fallback.
            payload["params"]["name"] = f"{normalized_srv}-{short_name}"
            async with httpx.AsyncClient(timeout=25.0) as client:
                resp = await client.post(self.litellm_mcp_url, headers=gw_headers, json=payload)
                if resp.status_code == 403:
                    raise PermissionError("MCP gateway denied tool call (403)")
                resp.raise_for_status()
                return self._parse_mcp_response(self._decode_mcp_response(resp))

        async with httpx.AsyncClient(timeout=25.0) as client:
            resp = await client.post(target_url, headers=headers, json=payload)
            if resp.status_code == 403:
                raise PermissionError(f"MCP server {server_name} denied tool '{short_name}' (403)")
            resp.raise_for_status()
            return self._parse_mcp_response(resp.json())

    @staticmethod
    def _decode_mcp_response(response: httpx.Response) -> dict[str, Any]:
        """Streamable HTTP may return JSON or a finite SSE response."""
        if "text/event-stream" not in response.headers.get("content-type", ""):
            return response.json()
        for event in response.text.replace("\r\n", "\n").split("\n\n"):
            data = "\n".join(line[5:].lstrip() for line in event.splitlines() if line.startswith("data:"))
            if not data:
                continue
            body = json.loads(data)
            if "result" in body or "error" in body:
                return body
        raise RuntimeError("MCP gateway returned no JSON-RPC result")

    @staticmethod
    def _parse_mcp_response(body: dict[str, Any]) -> Any:
        if "error" in body:
            err = body["error"]
            if err.get("code") == -32003:
                raise PermissionError(err.get("message", "Forbidden"))
            raise RuntimeError(f"MCP error: {err.get('message', err)}")
        result = body.get("result") or {}
        if result.get("isError"):
            content = result.get("content") or []
            message = content[0].get("text", "Tool failed") if content else "Tool failed"
            raise RuntimeError(f"MCP tool failed: {message}")
        if result.get("structuredContent") is not None:
            return result["structuredContent"]
        content = result.get("content") or []
        if content and isinstance(content[0], dict) and content[0].get("text"):
            text = content[0]["text"]
            try:
                return json.loads(text)
            except Exception:
                return text
        return result

    async def run_sandbox(self, code: str) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.sandbox_token}", "Content-Type": "application/json"}
        async with httpx.AsyncClient(timeout=25.0) as client:
            resp = await client.post(f"{self.sandbox_url}/run", headers=headers, json={"code": code})
            resp.raise_for_status()
            return resp.json()

    async def probe_sandbox(self) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {self.sandbox_token}"}
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(f"{self.sandbox_url}/probe", headers=headers)
            resp.raise_for_status()
            return resp.json()

    async def ask_research_agent(self, question: str) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.a2a_token}", "Content-Type": "application/json"}
        payload = {
            "jsonrpc": "2.0",
            "id": str(uuid.uuid4()),
            "method": "message/send",
            "params": {
                "id": str(uuid.uuid4()),
                "message": {
                    "role": "user",
                    "parts": [{"type": "text", "text": question}],
                },
            },
        }
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(f"{self.research_url}/", headers=headers, json=payload)
            resp.raise_for_status()
            body = resp.json()

        if "error" in body:
            raise RuntimeError(f"A2A error: {body['error']}")
        task = body.get("result") or {}
        state = (task.get("status") or {}).get("state")
        if state == "failed":
            return {"status": "failed", "error": (task.get("status") or {}).get("message", "Research failed"), "sources": []}

        answer = ""
        sources: list[str] = []
        for art in task.get("artifacts") or []:
            if art.get("name") == "answer":
                for p in art.get("parts") or []:
                    if p.get("type") == "text":
                        answer = p.get("text", "")
            elif art.get("name") == "sources":
                for p in art.get("parts") or []:
                    if p.get("type") == "data" and isinstance(p.get("data"), list):
                        sources = [str(s) for s in p["data"]]
        return {"status": state or "completed", "answer": answer, "sources": sources}
