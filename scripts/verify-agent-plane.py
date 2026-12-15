"""Live CP4/CP5 integration checks without provider chat calls."""
import json
import os
import subprocess
import sys
import time
import uuid
import httpx
from day28 import ROOT,read_env

sys.path.insert(0,str(ROOT))
E=read_env(ROOT/'.env')
LOG=[]
def record(text):LOG.append(text);print(text,flush=True)
def headers(token):return {'Authorization':'Bearer '+token,'Accept':'application/json, text/event-stream'}

def check():
 with httpx.Client(timeout=45) as c:
  def login(user):
   r=c.post('http://127.0.0.1:28101/auth/login',json={'username':user,'password':E[user.upper()+'_PASSWORD']});r.raise_for_status();return r.json()['access_token']
  analyst,viewer=login('analyst'),login('viewer')
  def call(tool,args):
   r=c.post('http://127.0.0.1:28101/tools/call',headers=headers(analyst),json={'tool':tool,'args':args});r.raise_for_status();return r.json()['result']
  tools=[]
  for port in [28112,28113,28114]:
   r=c.post(f'http://127.0.0.1:{port}/mcp',headers=headers(analyst),json={'jsonrpc':'2.0','id':1,'method':'tools/list'});r.raise_for_status();tools.extend(t['name'] for t in r.json()['result']['tools'])
  assert len(set(tools))>=8;record('3 MCP servers: '+', '.join(tools))
  account=call('read_crm',{'limit':1})['rows'][0]['id']
  for tool,port in [('read_erp',28112),('create_credit_request',28114)]:
   r=c.post('http://127.0.0.1:28101/tools/call',headers=headers(viewer),json={'tool':tool,'args':{}});assert r.status_code==403
   r=c.post(f'http://127.0.0.1:{port}/mcp',headers=headers(viewer),json={'jsonrpc':'2.0','id':2,'method':'tools/call','params':{'name':tool,'arguments':{}}});assert r.status_code==403
   record(f'{tool}: viewer denied at backend AND direct MCP')
  # Authenticated gateway route (actual /mcp, no direct fallback configured).
  r=c.post('http://127.0.0.1:28108/mcp',headers={'x-litellm-api-key':'Bearer '+E['AGENT_LITELLM_KEY'],'x-mcp-mcp_data-authorization':'Bearer '+analyst,'Accept':'application/json, text/event-stream'},json={'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'mcp_data-read_crm','arguments':{'account_id':account}}})
  r.raise_for_status()
  from services.agent_api.tool_clients import LiveToolGateway
  data=LiveToolGateway._parse_mcp_response(LiveToolGateway._decode_mcp_response(r))
  assert data.get('rows');record('LiteLLM /mcp forwards analyst JWT to mcp-data successfully')
  key='cp4-'+uuid.uuid4().hex
  args={'account_id':account,'requested_vnd':1000000,'reason':'CP4 idempotency integration','idempotency_key':key}
  a=call('create_credit_request',args);b=call('create_credit_request',args)
  assert a['request_id']==b['request_id'] and a['created'] and b['idempotent_replay']
  sql="SELECT count(*) FROM erp.credit_requests WHERE idempotency_key='"+key+"';"
  count=subprocess.check_output(['docker','compose','exec','-T','postgres','psql','-U','postgres','-d','capstone','-Atc',sql],text=True).strip()
  assert count=='1';record('create_credit_request replay: same request ID, SQL count = 1')
  card=c.get('http://127.0.0.1:28111/.well-known/agent-card.json');card.raise_for_status();assert card.json().get('skills')
  r=c.post('http://127.0.0.1:28111/',json={'jsonrpc':'2.0','id':1,'method':'message/send','params':{'question':'policy'}});assert r.status_code in (401,403);record('A2A card public; task without bearer rejected')
  probe=call('run_python',{'code':'print(sum(range(1,101)))'})
  assert probe['exit_code']==0 and '5050' in probe['stdout'];record('Sandbox real computation 1..100 = 5050, runtime='+probe['runtime'])
  no_network=call('run_python',{'code':"import socket; socket.create_connection(('1.1.1.1',443),timeout=2); print('NETWORK_CONNECTED')"})
  assert no_network['exit_code']!=0 and 'NETWORK_CONNECTED' not in no_network.get('stdout','');record('Sandbox real outbound connection rejected')
  record('PASS CP4 MCP/RBAC/idempotency/A2A auth + CP5 sandbox; chat/memory/HITL covered by acceptance separately')

if __name__=='__main__':
 try:check()
 except Exception as ex:
  record('FAILED: '+type(ex).__name__+'; secret-bearing detail omitted')
  raise SystemExit(1)
 finally:(ROOT/'evidence/cp4-cp5-live.txt').write_text(time.strftime('%Y-%m-%d %H:%M:%S %z')+'\n'+'\n'.join(LOG)+'\n')
