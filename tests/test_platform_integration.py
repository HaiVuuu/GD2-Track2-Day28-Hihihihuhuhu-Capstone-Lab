"""Regressions for gateway wiring and credential lifecycle, without Docker/LLM calls."""
import asyncio
import importlib.util
import json
from pathlib import Path
import shutil

import httpx
import pytest
from services.agent_api.tool_clients import LiveToolGateway


def test_gateway_uses_namespaced_tool_and_user_jwt(monkeypatch):
    monkeypatch.setenv('LITELLM_MCP_URL', 'http://gateway/mcp')
    monkeypatch.setenv('AGENT_LITELLM_KEY', 'virtual-key')
    original_client = httpx.AsyncClient
    seen = []
    def handler(req):
        seen.append(req)
        assert req.url.host == 'gateway'
        assert req.headers['x-litellm-api-key'] == 'Bearer virtual-key'
        assert req.headers['x-mcp-mcp_data-authorization'] == 'Bearer user-jwt'
        assert 'traceparent' not in req.headers
        assert req.headers['x-day28-agent-trace-id'] == 'a'*32
        assert json.loads(req.content)['params']['name'] == 'mcp_data-read_crm'
        return httpx.Response(200, json={'result': {'structuredContent': {'accounts': []}}})
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kw: original_client(transport=httpx.MockTransport(handler), **kw))
    result = asyncio.run(LiveToolGateway().call_mcp_tool('read_crm', {}, user_jwt='user-jwt', traceparent='00-'+'a'*32+'-'+'b'*16+'-01'))
    assert result == {'accounts': []} and len(seen) == 1


def test_configured_gateway_failure_is_not_hidden_by_direct_fallback(monkeypatch):
    monkeypatch.setenv('LITELLM_MCP_URL', 'http://gateway/mcp')
    original_client = httpx.AsyncClient
    seen = []
    def handler(req):
        seen.append(req.url.host)
        return httpx.Response(503)
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kw: original_client(transport=httpx.MockTransport(handler), **kw))
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(LiveToolGateway().call_mcp_tool('read_crm', {}, user_jwt='jwt'))
    assert seen == ['gateway']


def test_init_preserves_existing_credentials_and_uses_numeric_prices(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location('day28_lifecycle', root/'scripts/day28.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, 'ROOT', tmp_path)
    (tmp_path/'infra/litellm').mkdir(parents=True)
    shutil.copy(root/'infra/litellm/config.yaml', tmp_path/'infra/litellm/config.yaml')
    (tmp_path/'.llm.env').write_text('LLM_MODEL=test\nLLM_API_KEY=provider-secret\nLLM_INPUT_COST=0.000001\nLLM_OUTPUT_COST=0.000002\n')
    mod.init_env(); first=(tmp_path/'.env').read_bytes()
    mod.init_env(); assert (tmp_path/'.env').read_bytes() == first
    assert (tmp_path/'.env').stat().st_mode & 0o777 == 0o600
    assert (tmp_path/'.llm.env').stat().st_mode & 0o777 == 0o600
    values=mod.read_env(tmp_path/'.env')
    assert all(len(values[k]) >= 24 for k in mod.SECRET_NAMES)
    config=json.loads((tmp_path/'.work/litellm-config.json').read_text())
    assert config['model_list'][0]['model_info']['input_cost_per_token'] == 0.000001
    assert 'provider-secret' not in json.dumps(config)


def test_gateway_accepts_streamable_http_sse(monkeypatch):
    monkeypatch.setenv('LITELLM_MCP_URL', 'http://gateway/mcp')
    original_client = httpx.AsyncClient
    def handler(req):
        assert 'text/event-stream' in req.headers['accept']
        event = 'event: message\ndata: '+json.dumps({'result': {'structuredContent': {'gold_version': 7}}})+'\n\n'
        return httpx.Response(200, text=event, headers={'content-type':'text/event-stream'})
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kw: original_client(transport=httpx.MockTransport(handler), **kw))
    assert asyncio.run(LiveToolGateway().call_mcp_tool('query_gold', {}, user_jwt='jwt')) == {'gold_version':7}


def test_mcp_structured_content_serializes_postgres_datetime(monkeypatch):
    from datetime import datetime, timezone
    from fastapi.testclient import TestClient
    from services.common.auth import issue_token
    from services.common.mcp_http import MCPToolSpec, create_mcp_app
    monkeypatch.setenv('JWT_SECRET','unit-test-jwt-secret-with-32-characters')
    async def handler(args, claims):
        return {'rows':[{'id':'C-1','updated_at':datetime(2026,12,15,tzinfo=timezone.utc)}]}
    app=create_mcp_app('mcp-data',[MCPToolSpec('read_crm','Read CRM',{'type':'object','properties':{}},handler)])
    token=issue_token('analyst','analyst')
    response=TestClient(app).post('/mcp',headers={'Authorization':'Bearer '+token},json={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'read_crm','arguments':{}}})
    assert response.status_code==200
    assert response.json()['result']['structuredContent']['rows'][0]['updated_at'].startswith('2026-12-15')


def test_mcp_tool_error_is_not_returned_as_successful_data():
    with pytest.raises(RuntimeError, match='MCP tool failed'):
        LiveToolGateway._parse_mcp_response({'result':{'isError':True,'content':[{'type':'text','text':'Database unavailable'}]}})
