"""agent-api: FastAPI + LangChain/LangGraph conversational agent with Postgres memory, HITL approval, RBAC, and Langfuse tracing."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, Callable

from fastapi import Depends, FastAPI, Header, HTTPException, Response
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import MemorySaver
from langchain.agents import create_agent
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

from services.common.auth import (
    ALL_KNOWN_TOOLS,
    AuthError,
    Claims,
    ForbiddenError,
    check_tool_permission,
    issue_token,
    require_any_role,
    verify_auth_header,
)
from services.common.metrics import (
    AGENT_CHAT_SECONDS,
    AGENT_CHATS_TOTAL,
    AGENT_TOOL_DENIED_TOTAL,
    render_metrics,
)
from services.common.tracing import SafeLangfuseClient, new_traceparent, redact_secrets

from .prompt import SYSTEM_PROMPT
from .tool_clients import LiveToolGateway, ToolGateway, normalize_tool_name

logger = logging.getLogger(__name__)

ACCOUNT_ID_RE = re.compile(r"^C-\d+$")
MAX_REQUESTED_VND = 5_000_000_000


class LoginRequest(BaseModel):
    username: str
    password: str


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=8000)
    thread_id: str | None = None


class ResumeRequest(BaseModel):
    thread_id: str = Field(..., min_length=1)
    approve: bool


class DirectToolCallRequest(BaseModel):
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)


def compute_idempotency_key(thread_key: str, account_id: str, requested_vnd: int, reason: str) -> str:
    """Stable idempotency key derived from user intent (pseudocode/04-agent-hitl.md)."""
    canonical = f"{thread_key}|{account_id.strip()}|{int(requested_vnd)}|{reason.strip().lower()}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]


def _get_user_registry() -> dict[str, tuple[str, str]]:
    """Return username -> (password, role) mapping from environment variables."""
    users: dict[str, tuple[str, str]] = {}
    if os.environ.get("ANALYST_PASSWORD"):
        users["analyst"] = (os.environ["ANALYST_PASSWORD"], "analyst")
    if os.environ.get("VIEWER_PASSWORD"):
        users["viewer"] = (os.environ["VIEWER_PASSWORD"], "viewer")
    if os.environ.get("ADMIN_PASSWORD"):
        users["admin"] = (os.environ["ADMIN_PASSWORD"], "admin")
    return users


def _default_model_factory(traceparent: str) -> Any:
    litellm_url = os.environ.get("LITELLM_URL", "http://litellm:4000").rstrip("/")
    api_key = (
        os.environ.get("AGENT_LITELLM_KEY")
        or os.environ.get("LITELLM_API_KEY")
        or os.environ.get("LITELLM_MASTER_KEY", "dummy")
    )
    max_tokens = int(os.environ.get("AGENT_MAX_TOKENS", "4096"))
    return ChatOpenAI(
        model="llm",
        base_url=f"{litellm_url}/v1",
        api_key=api_key,
        temperature=0,
        max_tokens=max_tokens,
        timeout=60,
        max_retries=1,
        default_headers={"x-day28-agent-trace-id": traceparent.split("-")[1]},
        extra_body={"metadata": {"agent_trace_id": traceparent.split("-")[1]}},
    )


def _extract_interrupt_payload(state: Any) -> dict[str, Any] | None:
    tasks = getattr(state, "tasks", None) or []
    for task in tasks:
        interrupts = getattr(task, "interrupts", None) or []
        if interrupts:
            val = getattr(interrupts[0], "value", interrupts[0])
            return val if isinstance(val, dict) else {"message": str(val)}
    return None


def _extract_last_ai_text(messages: list[BaseMessage]) -> str:
    for msg in reversed(messages):
        if isinstance(msg, AIMessage):
            content = msg.content
            if isinstance(content, str) and content.strip():
                return content.strip()
            if isinstance(content, list):
                parts = [
                    p.get("text", "")
                    for p in content
                    if isinstance(p, dict) and p.get("type") == "text"
                ]
                joined = "\n".join(x for x in parts if x).strip()
                if joined:
                    return joined
    return ""


def _extract_tool_calls(messages: list[BaseMessage], start_idx: int) -> list[str]:
    names: list[str] = []
    for msg in messages[start_idx:]:
        # On HITL resume the AI call is already in the checkpoint; the new
        # ToolMessage proves which pending tool actually executed this turn.
        if isinstance(msg, ToolMessage) and msg.name:
            short = normalize_tool_name(msg.name)
            if short not in names:
                names.append(short)
        if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
            for tc in msg.tool_calls:
                raw = tc.get("name", "") if isinstance(tc, dict) else getattr(tc, "name", "")
                short = normalize_tool_name(str(raw))
                if short and short not in names:
                    names.append(short)
    return names


def create_app(
    *,
    gateway: ToolGateway | None = None,
    model_factory: Callable[[str], Any] | None = None,
    checkpointer: Any | None = None,
    langfuse: SafeLangfuseClient | None = None,
) -> FastAPI:
    tool_gateway = gateway or LiveToolGateway()
    make_model = model_factory or _default_model_factory
    tracer = langfuse or SafeLangfuseClient()

    state_holder: dict[str, Any] = {"checkpointer": checkpointer, "pg_cm": None}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if state_holder["checkpointer"] is None:
            agent_db_url = os.environ.get("AGENT_DB_URL", "")
            if agent_db_url and not agent_db_url.startswith("memory://"):
                from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

                cm = AsyncPostgresSaver.from_conn_string(agent_db_url)
                saver = await cm.__aenter__()
                await saver.setup()
                state_holder["pg_cm"] = cm
                state_holder["checkpointer"] = saver
            else:
                state_holder["checkpointer"] = MemorySaver()
        try:
            yield
        finally:
            if state_holder["pg_cm"] is not None:
                await state_holder["pg_cm"].__aexit__(None, None, None)

    app = FastAPI(title="agent-api", lifespan=lifespan)

    def get_checkpointer() -> Any:
        if state_holder["checkpointer"] is None:
            state_holder["checkpointer"] = MemorySaver()
        return state_holder["checkpointer"]

    async def get_current_user(authorization: str | None = Header(default=None)) -> tuple[Claims, str]:
        try:
            claims = verify_auth_header(authorization)
            raw_token = authorization.strip().split(" ", 1)[1].strip()  # type: ignore[union-attr]
            return claims, raw_token
        except AuthError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        except ForbiddenError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    def _build_role_tools(
        *,
        claims: Claims,
        user_jwt: str,
        thread_key: str,
        traceparent: str,
        trace_obj: Any,
        denied_tools: list[str],
    ) -> list[StructuredTool]:
        """Construct LangChain tools with role-based denial wrappers and HITL approval on writes."""

        def make_denied_tool(tool_name: str, description: str, args_schema: Any) -> StructuredTool:
            async def _deny(**kwargs: Any) -> str:
                if tool_name not in denied_tools:
                    denied_tools.append(tool_name)
                AGENT_TOOL_DENIED_TOTAL.labels(tool=tool_name, role=claims.role).inc()
                return f"TỪ CHỐI: Vai trò '{claims.role}' không có quyền sử dụng công cụ '{tool_name}'."

            return StructuredTool.from_function(
                coroutine=_deny,
                name=tool_name,
                description=description,
                args_schema=args_schema,
            )

        async def _call_mcp_with_trace(tool_name: str, args: dict[str, Any]) -> str:
            with tracer.tool_span(trace_obj, tool_name=tool_name, args=args) as holder:
                try:
                    res = await tool_gateway.call_mcp_tool(
                        tool_name,
                        args,
                        user_jwt=user_jwt,
                        traceparent=traceparent,
                    )
                    holder["output"] = res
                    return json.dumps(res, ensure_ascii=False, default=str)
                except PermissionError as exc:
                    if tool_name not in denied_tools:
                        denied_tools.append(tool_name)
                    AGENT_TOOL_DENIED_TOTAL.labels(tool=tool_name, role=claims.role).inc()
                    msg = f"TỪ CHỐI: {exc}"
                    holder["output"] = msg
                    return msg
                except Exception as exc:
                    msg = f"LỖI CÔNG CỤ ({tool_name}): {exc}"
                    holder["output"] = msg
                    return msg

        async def describe_dataset(name: str | None = None) -> str:
            args = {"name": name} if name else {}
            return await _call_mcp_with_trace("describe_dataset", args)

        async def read_crm(
            account_id: str | None = None,
            region: str | None = None,
            segment: str | None = None,
            limit: int = 20,
        ) -> str:
            args = {k: v for k, v in {"account_id": account_id, "region": region, "segment": segment, "limit": limit}.items() if v is not None}
            return await _call_mcp_with_trace("read_crm", args)

        async def read_erp(
            account_id: str | None = None,
            kind: str = "orders",
            status: str | None = None,
            limit: int = 20,
        ) -> str:
            args = {k: v for k, v in {"account_id": account_id, "kind": kind, "status": status, "limit": limit}.items() if v is not None}
            return await _call_mcp_with_trace("read_erp", args)

        async def query_gold(view: str = "account_facts", account_id: str | None = None) -> str:
            args: dict[str, Any] = {"view": view}
            if account_id:
                args["account_id"] = account_id
            return await _call_mcp_with_trace("query_gold", args)

        async def get_lineage(limit: int = 10) -> str:
            return await _call_mcp_with_trace("get_lineage", {"limit": limit})

        async def search_documents(query: str, top_k: int = 4, category: str | None = None) -> str:
            args: dict[str, Any] = {"query": query, "top_k": top_k}
            if category:
                args["category"] = category
            return await _call_mcp_with_trace("search_documents", args)

        async def get_document(doc_id: str) -> str:
            return await _call_mcp_with_trace("get_document", {"doc_id": doc_id})

        async def create_credit_request(account_id: str, requested_vnd: int, reason: str) -> str:
            # Validate BEFORE interrupting (prevents garbage interrupts like N/A, 0)
            if not isinstance(account_id, str) or not ACCOUNT_ID_RE.match(account_id.strip()):
                return "THAM SỐ KHÔNG HỢP LỆ: account_id phải có dạng C-<số> (vd: C-1001)."
            if isinstance(requested_vnd, bool) or not isinstance(requested_vnd, int) or requested_vnd <= 0 or requested_vnd > MAX_REQUESTED_VND:
                return f"THAM SỐ KHÔNG HỢP LỆ: requested_vnd phải là số nguyên dương <= {MAX_REQUESTED_VND}."
            if not isinstance(reason, str) or not reason.strip():
                return "THAM SỐ KHÔNG HỢP LỆ: lý do nâng hạn mức không được rỗng."

            clean_account = account_id.strip()
            clean_reason = reason.strip()

            with tracer.tool_span(
                trace_obj,
                tool_name="create_credit_request:approval",
                args={"account_id":clean_account,"requested_vnd":requested_vnd,"reason":clean_reason},
            ) as approval_span:
                approval_span["output"] = {"status":"approval_pending"}
                decision = interrupt(
                    {
                        "action": "create_credit_request",
                        "account_id": clean_account,
                        "requested_vnd": requested_vnd,
                        "reason": clean_reason,
                        "message": (
                            f"Cần phê duyệt nâng hạn mức {requested_vnd:,} VND cho khách hàng {clean_account}. "
                            f"Lý do: {clean_reason}"
                        ),
                    }
                )
                approved = bool(decision.get("approved")) if isinstance(decision, dict) else bool(decision)
                approval_span["output"] = {"approved": approved}
                if not approved:
                    return "Người duyệt đã từ chối yêu cầu nâng hạn mức. Không có bản ghi nào được tạo trong ERP."


            idem_key = compute_idempotency_key(thread_key, clean_account, requested_vnd, clean_reason)
            return await _call_mcp_with_trace(
                "create_credit_request",
                {
                    "account_id": clean_account,
                    "requested_vnd": requested_vnd,
                    "reason": clean_reason,
                    "idempotency_key": idem_key,
                },
            )

        async def run_python(code: str) -> str:
            with tracer.tool_span(trace_obj, tool_name="run_python", args={"code_len": len(code)}) as holder:
                try:
                    res = await tool_gateway.run_sandbox(code)
                    holder["output"] = res
                    return json.dumps(res, ensure_ascii=False)
                except Exception as exc:
                    msg = f"LỖI SANDBOX: {exc}"
                    holder["output"] = msg
                    return msg

        async def ask_research_agent(question: str) -> str:
            with tracer.tool_span(trace_obj, tool_name="ask_research_agent", args={"question": question}) as holder:
                try:
                    res = await tool_gateway.ask_research_agent(question)
                    holder["output"] = res
                    return json.dumps(res, ensure_ascii=False)
                except Exception as exc:
                    msg = f"LỖI RESEARCH AGENT: {exc}"
                    holder["output"] = msg
                    return msg

        tool_specs: list[tuple[str, Any, str]] = [
            ("describe_dataset", describe_dataset, "Mô tả danh mục bảng dữ liệu CRM, ERP và Lakehouse Gold."),
            ("read_crm", read_crm, "Đọc thông tin khách hàng CRM (tên, vùng, phân khúc, hạn mức credit_vnd)."),
            ("read_erp", read_erp, "Đọc đơn hàng (kind='orders') hoặc yêu cầu hạn mức (kind='credit_requests') trong ERP. Chỉ analyst/admin."),
            ("query_gold", query_gold, "Đọc tầng Gold (account_facts theo account_id hoặc region_summary), luôn kèm gold_version."),
            ("get_lineage", get_lineage, "Đọc lịch sử OpenLineage của pipeline Lakehouse."),
            ("search_documents", search_documents, "Tìm kiếm ngữ nghĩa trong tài liệu chính sách nội bộ (lọc theo vai trò)."),
            ("get_document", get_document, "Đọc chi tiết một tài liệu chính sách theo mã doc_id (vd: DOC-VENDOR-07)."),
            ("create_credit_request", create_credit_request, "Tạo yêu cầu nâng hạn mức ERP (cần phê duyệt người dùng, idempotent). Chỉ analyst/admin."),
            ("run_python", run_python, "Chạy mã Python trong sandbox cô lập không mạng để tính toán chính xác."),
            ("ask_research_agent", ask_research_agent, "Nhờ research-agent (A2A) tra cứu và tổng hợp chính sách nội bộ kèm trích dẫn [DOC-...]. Chỉ analyst/admin."),
        ]

        built: list[StructuredTool] = []
        for name, fn, desc in tool_specs:
            typed_tool = StructuredTool.from_function(coroutine=fn, name=name, description=desc)
            if check_tool_permission(claims.role, name):
                built.append(typed_tool)
            else:
                built.append(make_denied_tool(name, desc, typed_tool.args_schema))
        return built

    async def _run_graph(
        *,
        claims: Claims,
        user_jwt: str,
        thread_id: str,
        graph_input: Any,
        input_label: str,
    ) -> dict[str, Any]:
        started = time.monotonic()
        thread_key = f"{claims.sub}:{thread_id}"
        trace_id, traceparent = new_traceparent()
        trace_obj = tracer.start_chat_trace(
            trace_id=trace_id,
            session_id=thread_key,
            user_id=claims.sub,
            message=input_label,
            metadata={"role": claims.role, "thread_id": thread_id},
        )
        denied_tools: list[str] = []
        config = {"configurable": {"thread_id": thread_key}}
        saver = get_checkpointer()

        try:
            tools = _build_role_tools(
                claims=claims,
                user_jwt=user_jwt,
                thread_key=thread_key,
                traceparent=traceparent,
                trace_obj=trace_obj,
                denied_tools=denied_tools,
            )
            model = make_model(traceparent)
            agent = create_agent(
                model=model,
                tools=tools,
                system_prompt=SYSTEM_PROMPT,
                checkpointer=saver,
            )

            logger.warning("Chat stage graph-ready trace=%s elapsed=%.2fs", trace_id, time.monotonic()-started)
            prev_state = await agent.aget_state(config)
            prev_len = len((prev_state.values or {}).get("messages", [])) if prev_state else 0

            logger.warning("Chat stage checkpoint-read trace=%s elapsed=%.2fs", trace_id, time.monotonic()-started)
            result = await agent.ainvoke(graph_input, config=config)
            logger.warning("Chat stage graph-complete trace=%s elapsed=%.2fs", trace_id, time.monotonic()-started)
            state = await agent.aget_state(config)
            messages: list[BaseMessage] = list((state.values or {}).get("messages", []))
            tool_calls = _extract_tool_calls(messages, prev_len)

            intr = _extract_interrupt_payload(state)
            if intr is not None:
                AGENT_CHATS_TOTAL.labels(outcome="approval_required").inc()
                AGENT_CHAT_SECONDS.observe(time.monotonic() - started)
                resp_payload = {
                    "thread_id": thread_id,
                    "status": "approval_required",
                    "answer": intr.get("message", "Yêu cầu cần được phê duyệt trước khi ghi vào ERP."),
                    "tool_calls": tool_calls,
                    "denied_tools": denied_tools,
                    "interrupt": intr,
                }
                tracer.finish_chat_trace(trace_obj, output=resp_payload)
                return resp_payload

            answer = _extract_last_ai_text(messages)
            # Empty-answer recovery (if model exhausted reasoning tokens)
            if not answer:
                retry_res = await agent.ainvoke(
                    {"messages": [HumanMessage(content="Hãy tổng hợp câu trả lời tiếng Việt ngắn gọn dựa trên kết quả công cụ vừa gọi.")]},
                    config=config,
                )
                messages = list(retry_res.get("messages", messages))
                answer = _extract_last_ai_text(messages) or "Xin lỗi, hệ thống không thể tổng hợp câu trả lời lúc này."

            AGENT_CHATS_TOTAL.labels(outcome="ok").inc()
            AGENT_CHAT_SECONDS.observe(time.monotonic() - started)
            resp_payload = {
                "thread_id": thread_id,
                "status": "done",
                "answer": answer,
                "tool_calls": tool_calls,
                "denied_tools": denied_tools,
            }
            tracer.finish_chat_trace(trace_obj, output=resp_payload)
            return resp_payload
        except Exception as exc:
            AGENT_CHATS_TOTAL.labels(outcome="error").inc()
            AGENT_CHAT_SECONDS.observe(time.monotonic() - started)
            logger.error("Chat execution error: %s", redact_secrets(str(exc)))
            tracer.finish_chat_trace(trace_obj, output={"error": str(exc)})
            raise HTTPException(status_code=500, detail=f"Agent execution failed: {redact_secrets(str(exc))}") from exc

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/metrics")
    async def metrics() -> Response:
        payload, content_type = render_metrics()
        return Response(content=payload, media_type=content_type)

    @app.post("/auth/login")
    async def login(req: LoginRequest) -> dict[str, str]:
        users = _get_user_registry()
        entry = users.get(req.username)
        if not entry:
            raise HTTPException(status_code=401, detail="Invalid credentials")
        expected_pw, role = entry
        if not hmac.compare_digest(req.password.encode("utf-8"), expected_pw.encode("utf-8")):
            raise HTTPException(status_code=401, detail="Invalid credentials")
        token = issue_token(sub=req.username, role=role, ttl=3600)
        return {"access_token": token, "token_type": "bearer", "role": role}

    @app.post("/chat")
    async def chat(
        req: ChatRequest,
        auth: tuple[Claims, str] = Depends(get_current_user),
    ) -> dict[str, Any]:
        claims, user_jwt = auth
        thread_id = req.thread_id or str(uuid.uuid4())
        return await _run_graph(
            claims=claims,
            user_jwt=user_jwt,
            thread_id=thread_id,
            graph_input={"messages": [HumanMessage(content=req.message)]},
            input_label=req.message,
        )

    @app.post("/chat/resume")
    async def chat_resume(
        req: ResumeRequest,
        auth: tuple[Claims, str] = Depends(get_current_user),
    ) -> dict[str, Any]:
        claims, user_jwt = auth
        try:
            require_any_role(claims, ("analyst", "admin"))
        except ForbiddenError as exc:
            AGENT_TOOL_DENIED_TOTAL.labels(tool="create_credit_request", role=claims.role).inc()
            raise HTTPException(status_code=403, detail=str(exc)) from exc

        return await _run_graph(
            claims=claims,
            user_jwt=user_jwt,
            thread_id=req.thread_id,
            graph_input=Command(resume={"approved": req.approve, "by": claims.sub}),
            input_label=f"resume(approve={req.approve})",
        )

    @app.get("/threads/{thread_id}")
    async def get_thread(
        thread_id: str,
        auth: tuple[Claims, str] = Depends(get_current_user),
    ) -> dict[str, Any]:
        claims, _ = auth
        thread_key = f"{claims.sub}:{thread_id}"
        saver = get_checkpointer()
        config = {"configurable": {"thread_id": thread_key}}
        tup = await saver.aget_tuple(config)
        if tup is None:
            raise HTTPException(status_code=404, detail="Thread not found")

        channel_values = tup.checkpoint.get("channel_values") or {}
        messages: list[BaseMessage] = list(channel_values.get("messages") or [])
        last_summary = []
        for m in messages[-5:]:
            content = m.content if isinstance(m.content, str) else str(m.content)
            last_summary.append({"type": m.type, "content": content[:300]})
        return {
            "thread_id": thread_id,
            "messages": len(messages),
            "checkpoint_id": tup.checkpoint.get("id"),
            "last": last_summary,
        }

    @app.post("/tools/call")
    async def direct_tool_call(
        req: DirectToolCallRequest,
        auth: tuple[Claims, str] = Depends(get_current_user),
    ) -> dict[str, Any]:
        claims, user_jwt = auth
        tool_name = normalize_tool_name(req.tool)
        if tool_name not in ALL_KNOWN_TOOLS:
            raise HTTPException(status_code=404, detail=f"Unknown tool: {req.tool}")

        if not check_tool_permission(claims.role, tool_name):
            AGENT_TOOL_DENIED_TOTAL.labels(tool=tool_name, role=claims.role).inc()
            raise HTTPException(status_code=403, detail=f"Role '{claims.role}' is forbidden from calling '{tool_name}'")

        _, traceparent = new_traceparent()
        try:
            if tool_name == "run_python":
                code = str(req.args.get("code", ""))
                result = await tool_gateway.run_sandbox(code)
            elif tool_name == "ask_research_agent":
                question = str(req.args.get("question", ""))
                result = await tool_gateway.ask_research_agent(question)
            else:
                result = await tool_gateway.call_mcp_tool(
                    tool_name,
                    req.args,
                    user_jwt=user_jwt,
                    traceparent=traceparent,
                )
            return {"tool": tool_name, "result": result}
        except PermissionError as exc:
            AGENT_TOOL_DENIED_TOTAL.labels(tool=tool_name, role=claims.role).inc()
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/sandbox/probe")
    async def sandbox_probe(auth: tuple[Claims, str] = Depends(get_current_user)) -> dict[str, str]:
        try:
            return await tool_gateway.probe_sandbox()
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Sandbox probe failed: {exc}") from exc

    return app


app = create_app()
