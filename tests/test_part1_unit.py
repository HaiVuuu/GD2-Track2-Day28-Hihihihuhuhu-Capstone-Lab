"""Offline unit & integration test suite for Part 1 (Auth/RBAC, 3 MCP servers, Sandbox, A2A, Agent API)."""

from __future__ import annotations

import base64
import json
import os
import time
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver

os.environ.setdefault("JWT_SECRET", "test-jwt-secret-key-at-least-32-chars!!")
os.environ.setdefault("SANDBOX_TOKEN", "test-sandbox-token-secret-24chars")
os.environ.setdefault("A2A_TOKEN", "test-a2a-token-secret-24chars!!")
os.environ.setdefault("ANALYST_PASSWORD", "analyst-pass-123")
os.environ.setdefault("VIEWER_PASSWORD", "viewer-pass-123")

from services.agent_api.app import compute_idempotency_key, create_app as create_agent_app
from services.common.auth import (
    AuthError,
    ForbiddenError,
    allowed_min_roles,
    check_tool_permission,
    issue_token,
    verify_token,
)
from services.mcp_actions.app import create_app as create_mcp_actions_app, derive_request_id
from services.mcp_data.app import create_app as create_mcp_data_app
from services.mcp_knowledge.app import create_app as create_mcp_knowledge_app
from services.research_agent.app import create_app as create_research_app
from services.sandbox_runner.app import create_app as create_sandbox_app


# ---------------------------------------------------------------------------
# 1. JWT & 2-layer RBAC tests
# ---------------------------------------------------------------------------


def test_jwt_issue_verify_and_security():
    tok = issue_token("analyst", "analyst", ttl=120)
    claims = verify_token(tok)
    assert claims.sub == "analyst"
    assert claims.role == "analyst"

    # Reject alg=none attack
    header_b64 = base64.urlsafe_b64encode(json.dumps({"alg": "none", "typ": "JWT"}).encode()).decode().rstrip("=")
    payload_b64 = base64.urlsafe_b64encode(
        json.dumps({"iss": "vin-day28", "sub": "admin", "role": "admin", "exp": int(time.time()) + 300}).encode()
    ).decode().rstrip("=")
    none_token = f"{header_b64}.{payload_b64}."
    with pytest.raises(AuthError):
        verify_token(none_token)

    # Reject wrong secret
    bad_tok = issue_token("analyst", "analyst", ttl=120, secret="different-secret-key-32-chars-long")
    with pytest.raises(AuthError):
        verify_token(bad_tok)


def test_rbac_matrix_and_qdrant_min_roles():
    assert check_tool_permission("viewer", "read_crm") is True
    assert check_tool_permission("viewer", "read_erp") is False
    assert check_tool_permission("viewer", "create_credit_request") is False
    assert check_tool_permission("viewer", "ask_research_agent") is False
    assert check_tool_permission("viewer", "run_python") is True

    assert check_tool_permission("analyst", "read_erp") is True
    assert check_tool_permission("analyst", "create_credit_request") is True
    assert check_tool_permission("analyst", "ask_research_agent") is True

    assert check_tool_permission("research", "search_documents") is True
    assert check_tool_permission("research", "read_crm") is False
    assert check_tool_permission("research", "create_credit_request") is False

    assert allowed_min_roles("viewer") == ["viewer"]
    assert allowed_min_roles("research") == ["viewer"]
    assert allowed_min_roles("analyst") == ["viewer", "analyst"]
    assert allowed_min_roles("admin") == ["viewer", "analyst", "admin"]


# ---------------------------------------------------------------------------
# 2. MCP Data Server tests
# ---------------------------------------------------------------------------


class FakeDataBackend:
    async def read_crm(self, *, account_id, region, segment, limit):
        return [{"id": account_id or "C-1001", "display_name": "Cong ty A", "region": "Ha Noi", "segment": "mid", "credit_vnd": 500_000_000}]

    async def read_erp(self, *, account_id, kind, status, limit):
        return [{"id": "O-9001", "account_id": account_id or "C-1001", "amount_vnd": 100_000_000, "status": "confirmed"}]

    async def query_gold(self, *, view, account_id):
        return {"view": view, "gold_version": 7, "data": {"account_id": account_id, "confirmed_total_vnd": 350_000_000}}

    async def get_lineage(self, *, limit):
        return {"events": [{"eventType": "COMPLETE", "job": "gold", "rowCount": 200}], "count": 1}


def test_mcp_data_rbac_and_tools():
    app = create_mcp_data_app(FakeDataBackend())
    client = TestClient(app)

    assert client.get("/health").status_code == 200

    viewer_jwt = issue_token("viewer", "viewer")
    analyst_jwt = issue_token("analyst", "analyst")

    # tools/list exposes all 5 tools
    r_list = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    names = {t["name"] for t in r_list.json()["result"]["tools"]}
    assert names == {"describe_dataset", "read_crm", "read_erp", "query_gold", "get_lineage"}

    # viewer can call read_crm via LiteLLM forwarded header
    r_crm = client.post(
        "/mcp",
        headers={"x-mcp-mcp_data-authorization": f"Bearer {viewer_jwt}"},
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "read_crm", "arguments": {"account_id": "C-1001"}}},
    )
    assert r_crm.status_code == 200
    assert r_crm.json()["result"]["structuredContent"]["rows"][0]["id"] == "C-1001"

    # viewer is DENIED on read_erp (2nd-layer RBAC -> 403)
    r_denied = client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {viewer_jwt}"},
        json={"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "read_erp", "arguments": {"account_id": "C-1001"}}},
    )
    assert r_denied.status_code == 403

    # analyst succeeds on read_erp & query_gold
    r_erp = client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {analyst_jwt}"},
        json={"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "read_erp", "arguments": {"account_id": "C-1001"}}},
    )
    assert r_erp.status_code == 200
    assert r_erp.json()["result"]["structuredContent"]["rows"][0]["id"] == "O-9001"

    r_gold = client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {analyst_jwt}"},
        json={"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "query_gold", "arguments": {"view": "account_facts", "account_id": "C-1001"}}},
    )
    assert r_gold.json()["result"]["structuredContent"]["gold_version"] == 7


# ---------------------------------------------------------------------------
# 3. MCP Knowledge Server tests (in-query Qdrant role filtering)
# ---------------------------------------------------------------------------


class FakeKnowledgeBackend:
    def __init__(self) -> None:
        self.docs = [
            {"doc_id": "DOC-CREDIT-01", "title": "Chinh sach han muc", "category": "credit", "min_role": "viewer", "content": "Tran SME 400 trieu."},
            {"doc_id": "DOC-OPS-09", "title": "Noi bo analyst", "category": "ops", "min_role": "analyst", "content": "Chi danh cho analyst."},
        ]
        self.last_allowed_roles: list[str] = []

    async def search_documents(self, *, query, top_k, allowed_roles, category):
        self.last_allowed_roles = allowed_roles
        return [d for d in self.docs if d["min_role"] in allowed_roles][:top_k]

    async def get_document(self, *, doc_id, allowed_roles):
        self.last_allowed_roles = allowed_roles
        for d in self.docs:
            if d["doc_id"] == doc_id and d["min_role"] in allowed_roles:
                return d
        return None


def test_mcp_knowledge_role_filtering():
    backend = FakeKnowledgeBackend()
    client = TestClient(create_mcp_knowledge_app(backend))

    viewer_jwt = issue_token("viewer", "viewer")
    analyst_jwt = issue_token("analyst", "analyst")

    r_v = client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {viewer_jwt}"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "search_documents", "arguments": {"query": "han muc"}}},
    )
    assert backend.last_allowed_roles == ["viewer"]
    assert len(r_v.json()["result"]["structuredContent"]["hits"]) == 1

    r_v_get = client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {viewer_jwt}"},
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "get_document", "arguments": {"doc_id": "DOC-OPS-09"}}},
    )
    assert r_v_get.json()["result"]["structuredContent"]["found"] is False

    r_a_get = client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {analyst_jwt}"},
        json={"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "get_document", "arguments": {"doc_id": "DOC-OPS-09"}}},
    )
    assert backend.last_allowed_roles == ["viewer", "analyst"]
    assert r_a_get.json()["result"]["structuredContent"]["found"] is True


# ---------------------------------------------------------------------------
# 4. MCP Actions Server tests (idempotency & RBAC)
# ---------------------------------------------------------------------------


class FakeActionsBackend:
    def __init__(self) -> None:
        self.accounts = {"C-1001"}
        self.records: dict[str, dict[str, Any]] = {}

    async def create_credit_request(self, *, account_id, requested_vnd, reason, idempotency_key):
        if account_id not in self.accounts:
            raise ValueError(f"Account '{account_id}' not found")
        if idempotency_key in self.records:
            rec = self.records[idempotency_key]
            return {"request_id": rec["id"], "status": rec["status"], "created": False, "idempotent_replay": True}
        req_id = derive_request_id(idempotency_key)
        self.records[idempotency_key] = {"id": req_id, "status": "submitted", "account_id": account_id, "requested_vnd": requested_vnd}
        return {"request_id": req_id, "status": "submitted", "created": True, "idempotent_replay": False}


def test_mcp_actions_idempotency_and_rbac():
    backend = FakeActionsBackend()
    client = TestClient(create_mcp_actions_app(backend))

    viewer_jwt = issue_token("viewer", "viewer")
    analyst_jwt = issue_token("analyst", "analyst")

    args = {
        "account_id": "C-1001",
        "requested_vnd": 200_000_000,
        "reason": "Mo rong kinh doanh",
        "idempotency_key": "idem-key-12345678",
    }

    # Viewer forbidden
    r_v = client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {viewer_jwt}"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "create_credit_request", "arguments": args}},
    )
    assert r_v.status_code == 403

    # First call creates 1 row
    r1 = client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {analyst_jwt}"},
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "create_credit_request", "arguments": args}},
    )
    res1 = r1.json()["result"]["structuredContent"]
    assert res1["created"] is True and res1["idempotent_replay"] is False
    assert res1["request_id"].startswith("R-")

    # Second call with same key replays without creating duplicate
    r2 = client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {analyst_jwt}"},
        json={"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "create_credit_request", "arguments": args}},
    )
    res2 = r2.json()["result"]["structuredContent"]
    assert res2["created"] is False and res2["idempotent_replay"] is True
    assert res2["request_id"] == res1["request_id"]
    assert len(backend.records) == 1


# ---------------------------------------------------------------------------
# 5. Sandbox Runner tests
# ---------------------------------------------------------------------------


class FakeSandboxExecutor:
    def probe(self):
        return {"kernel": "6.6.0-test", "runtime": "runc"}

    def run_code(self, code: str):
        if "sleep" in code:
            return {"exit_code": 137, "timed_out": True, "stdout": "", "stderr": "killed", "oom_killed": False, "runtime": "runc", "seconds": 10.0}
        return {"exit_code": 0, "timed_out": False, "stdout": "5050\n", "stderr": "", "oom_killed": False, "runtime": "runc", "seconds": 0.05}


def test_sandbox_runner_auth_and_outcomes():
    client = TestClient(create_sandbox_app(FakeSandboxExecutor()))
    assert client.get("/health").status_code == 200
    assert client.post("/run", json={"code": "print(1)"}).status_code == 401

    hdr = {"Authorization": f"Bearer {os.environ['SANDBOX_TOKEN']}"}
    probe = client.get("/probe", headers=hdr)
    assert probe.status_code == 200 and probe.json()["runtime"] == "runc"

    ok = client.post("/run", headers=hdr, json={"code": "print(sum(range(101)))"})
    assert ok.status_code == 200 and ok.json()["stdout"].strip() == "5050"

    to = client.post("/run", headers=hdr, json={"code": "import time; time.sleep(20)"})
    assert to.status_code == 200 and to.json()["timed_out"] is True and to.json()["exit_code"] == 137


# ---------------------------------------------------------------------------
# 6. A2A Research Agent tests
# ---------------------------------------------------------------------------


class FakeResearchBackend:
    def __init__(self) -> None:
        self.seen_role: str | None = None

    async def search_policies(self, question: str, token: str, top_k: int = 4):
        claims = verify_token(token)
        self.seen_role = claims.role
        return [{"doc_id": "DOC-CREDIT-01", "title": "Tran han muc", "content": "SME 400tr, Mid 2ty, Enterprise 10ty"}]

    async def synthesize(self, question: str, hits: list[dict[str, Any]]) -> str:
        return "Trần hạn mức: SME 400 triệu, Mid 2 tỷ, Enterprise 10 tỷ [DOC-CREDIT-01]."


def test_a2a_research_agent_card_and_rpc():
    backend = FakeResearchBackend()
    client = TestClient(create_research_app(backend))

    # Public agent card (no auth required)
    card = client.get("/.well-known/agent-card.json")
    assert card.status_code == 200
    assert card.json()["skills"][0]["id"] == "policy-research"

    # POST / requires A2A_TOKEN
    rpc_body = {
        "jsonrpc": "2.0",
        "id": "1",
        "method": "message/send",
        "params": {"message": {"role": "user", "parts": [{"type": "text", "text": "Trần hạn mức?"}]}},
    }
    assert client.post("/", json=rpc_body).status_code == 401

    resp = client.post("/", headers={"Authorization": f"Bearer {os.environ['A2A_TOKEN']}"}, json=rpc_body)
    assert resp.status_code == 200
    task = resp.json()["result"]
    assert task["status"]["state"] == "completed"
    assert backend.seen_role == "research"
    artifacts = {a["name"]: a["parts"] for a in task["artifacts"]}
    assert "DOC-CREDIT-01" in artifacts["answer"][0]["text"]
    assert artifacts["sources"][0]["data"] == ["DOC-CREDIT-01"]


# ---------------------------------------------------------------------------
# 7. Agent API tests (Login, /tools/call RBAC, HITL Interrupt/Resume, Thread Isolation)
# ---------------------------------------------------------------------------


class FakeToolGateway:
    def __init__(self) -> None:
        self.created_keys: dict[str, str] = {}

    async def call_mcp_tool(self, tool_name: str, args: dict[str, Any], *, user_jwt: str, traceparent: str | None = None):
        if tool_name == "read_crm":
            return {"count": 1, "rows": [{"id": "C-1001", "display_name": "Cong ty A", "credit_vnd": 500_000_000}]}
        if tool_name == "create_credit_request":
            key = args["idempotency_key"]
            if key in self.created_keys:
                return {"request_id": self.created_keys[key], "status": "submitted", "created": False, "idempotent_replay": True}
            rid = derive_request_id(key)
            self.created_keys[key] = rid
            return {"request_id": rid, "status": "submitted", "created": True, "idempotent_replay": False}
        return {"ok": True}

    async def run_sandbox(self, code: str):
        return {"exit_code": 0, "timed_out": False, "stdout": "42\n", "stderr": "", "oom_killed": False, "runtime": "runc", "seconds": 0.02}

    async def probe_sandbox(self):
        return {"kernel": "6.6.0-test", "runtime": "runc"}

    async def ask_research_agent(self, question: str):
        return {"status": "completed", "answer": "Trần SME 400 triệu [DOC-CREDIT-01].", "sources": ["DOC-CREDIT-01"]}


class BindableFakeChatModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def test_agent_api_login_rbac_hitl_and_isolation():
    gw = FakeToolGateway()
    # Scripted responses for HITL flow:
    # Turn 1: agent calls create_credit_request -> triggers interrupt
    # Turn 2 (after resume approve=True): agent summarizes created R-...
    scripted = [
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "create_credit_request",
                    "args": {"account_id": "C-1001", "requested_vnd": 250_000_000, "reason": "Mo rong dai ly"},
                    "id": "call_1",
                }
            ],
        ),
        AIMessage(content="Đã tạo yêu cầu nâng hạn mức thành công trong ERP."),
    ]
    model_iter = iter(scripted)

    def fake_model_factory(traceparent: str):
        return BindableFakeChatModel(messages=model_iter)

    app = create_agent_app(
        gateway=gw,
        model_factory=fake_model_factory,
        checkpointer=MemorySaver(),
    )
    client = TestClient(app)

    # Health & Login
    assert client.get("/health").status_code == 200
    assert client.post("/auth/login", json={"username": "analyst", "password": "wrong"}).status_code == 401

    analyst_tok = client.post("/auth/login", json={"username": "analyst", "password": os.environ["ANALYST_PASSWORD"]}).json()["access_token"]
    viewer_tok = client.post("/auth/login", json={"username": "viewer", "password": os.environ["VIEWER_PASSWORD"]}).json()["access_token"]

    # /tools/call RBAC & 404
    assert client.post("/tools/call", headers={"Authorization": f"Bearer {viewer_tok}"}, json={"tool": "read_erp", "args": {}}).status_code == 403
    assert client.post("/tools/call", headers={"Authorization": f"Bearer {analyst_tok}"}, json={"tool": "nonexistent", "args": {}}).status_code == 404
    assert client.post("/tools/call", headers={"Authorization": f"Bearer {viewer_tok}"}, json={"tool": "read_crm", "args": {"account_id": "C-1001"}}).status_code == 200

    # HITL chat -> approval_required
    chat_res = client.post(
        "/chat",
        headers={"Authorization": f"Bearer {analyst_tok}"},
        json={"message": "Tạo yêu cầu nâng hạn mức 250000000 VND cho C-1001, lý do Mo rong dai ly"},
    )
    assert chat_res.status_code == 200
    body = chat_res.json()
    assert body["status"] == "approval_required"
    assert body["interrupt"]["account_id"] == "C-1001"
    tid = body["thread_id"]

    # Viewer cannot approve -> 403
    v_resume = client.post(
        "/chat/resume",
        headers={"Authorization": f"Bearer {viewer_tok}"},
        json={"thread_id": tid, "approve": True},
    )
    assert v_resume.status_code == 403

    # Thread isolation: viewer cannot read analyst's thread -> 404
    assert client.get(f"/threads/{tid}", headers={"Authorization": f"Bearer {viewer_tok}"}).status_code == 404

    # Analyst approves -> writes via mcp-actions
    a_resume = client.post(
        "/chat/resume",
        headers={"Authorization": f"Bearer {analyst_tok}"},
        json={"thread_id": tid, "approve": True},
    )
    assert a_resume.status_code == 200
    assert a_resume.json()["status"] == "done"
    assert "create_credit_request" in a_resume.json()["tool_calls"]
    assert len(gw.created_keys) == 1

    # Analyst can read own thread
    t_info = client.get(f"/threads/{tid}", headers={"Authorization": f"Bearer {analyst_tok}"})
    assert t_info.status_code == 200 and t_info.json()["messages"] >= 3

    # Sandbox probe & Prometheus metrics
    assert client.get("/sandbox/probe", headers={"Authorization": f"Bearer {analyst_tok}"}).json()["runtime"] == "runc"
    metrics_text = client.get("/metrics").text
    assert "day28_agent_chats_total" in metrics_text
    assert "day28_agent_tool_denied_total" in metrics_text

    # Stable idempotency key check
    k1 = compute_idempotency_key("analyst:t1", "C-1001", 250_000_000, "Mo rong")
    k2 = compute_idempotency_key("analyst:t1", "C-1001", 250_000_000, "  mo rong ")
    assert k1 == k2 and 8 <= len(k1) <= 80
