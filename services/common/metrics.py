"""Shared Prometheus metric definitions with fixed names from docs/API-SPEC.md."""

from __future__ import annotations

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

AGENT_CHATS_TOTAL = Counter(
    "day28_agent_chats_total",
    "Total chat requests handled by agent-api",
    ["outcome"],
)

AGENT_CHAT_SECONDS = Histogram(
    "day28_agent_chat_seconds",
    "Latency of chat requests in seconds",
    buckets=(0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 20.0, 45.0, 90.0),
)

AGENT_TOOL_DENIED_TOTAL = Counter(
    "day28_agent_tool_denied_total",
    "Total tool invocations denied by RBAC",
    ["tool", "role"],
)

MCP_TOOL_CALLS_TOTAL = Counter(
    "day28_mcp_tool_calls_total",
    "Total MCP tool invocations by server, tool, and outcome",
    ["server", "tool", "outcome"],
)

SANDBOX_RUNS_TOTAL = Counter(
    "day28_sandbox_runs_total",
    "Total sandbox-runner executions by outcome",
    ["outcome"],
)

A2A_TASKS_TOTAL = Counter(
    "day28_a2a_tasks_total",
    "Total A2A research-agent tasks by outcome",
    ["outcome"],
)


def render_metrics() -> tuple[bytes, str]:
    """Return Prometheus exposition payload and content-type."""
    return generate_latest(), CONTENT_TYPE_LATEST
