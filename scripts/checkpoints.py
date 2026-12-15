"""Live CP1/CP6 checks; only summary evidence is persisted."""
import argparse
import base64
import json
from pathlib import Path
import time
import urllib.error
import urllib.parse
import urllib.request
from day28 import ROOT, read_env, request, compose

E=read_env(ROOT/'.env')
P='http://127.0.0.1:28106'
LOG=[]
def record(line):LOG.append(line);print(line,flush=True)
def query(expr):return request(P+'/api/v1/query?'+urllib.parse.urlencode({'query':expr}))['data']['result']
def denied(url, key=None, header='Authorization'):
    try:request(url,key,header=header)
    except urllib.error.HTTPError as err:
        assert err.code in (401,403),f'Expected auth rejection, got {err.code}'
        return
    raise AssertionError('Unauthenticated request unexpectedly succeeded')
def cp1():
    denied('http://127.0.0.1:28107/collections',header='api-key')
    denied('http://127.0.0.1:28108/v1/models','invalid-key')
    record('Qdrant missing key and LiteLLM invalid key: rejected')
    for keyname in ['AGENT_LITELLM_KEY','RESEARCH_LITELLM_KEY','EMBED_LITELLM_KEY']:
        info=request('http://127.0.0.1:28108/key/info',E[keyname])['info']
        assert info.get('max_budget') is not None
        record(f'{keyname}: max_budget={info["max_budget"]} USD; spend={info.get("spend",0)} USD')
    body=request('http://127.0.0.1:28108/v1/embeddings',E['EMBED_LITELLM_KEY'],{'model':'embed','input':'Ai được phê duyệt hạn mức tín dụng?'})
    assert len(body['data'][0]['embedding'])==384
    record('Alias embed: 384 dimensions')
    body=request('http://127.0.0.1:28108/v1/chat/completions',E['AGENT_LITELLM_KEY'],{'model':'llm','messages':[{'role':'user','content':'Trả lời một từ tiếng Việt: chào'}],'max_tokens':20})
    assert body['choices'][0]['message'].get('content')
    record('Alias llm: provider completion received (content omitted)')
    sql="SELECT current_setting('wal_level'), EXISTS(SELECT 1 FROM pg_extension WHERE extname='vector');"
    result=compose('exec','-T','postgres','psql','-U','postgres','-d','capstone','-Atc',sql,capture=True)
    assert 'logical|t' in result.stdout
    record('Postgres: logical WAL, vector extension enabled')
    req=urllib.request.Request('http://127.0.0.1:28108/metrics/',headers={'Authorization':'Bearer '+E['LITELLM_MASTER_KEY']})
    with urllib.request.urlopen(req,timeout=15) as r:assert b'litellm_' in r.read()
    record('LiteLLM /metrics/: litellm_* present')
def cp6():
    targets=request(P+'/api/v1/targets')['data']['activeTargets']
    assert len(targets)==10 and all(t['health']=='up' for t in targets)
    record('Prometheus: 10/10 targets UP')
    rules=request(P+'/api/v1/rules')['data']['groups']
    assert any(g['name']=='day28-slo' for g in rules)
    assert all(r.get('health')=='ok' for g in rules for r in g['rules'])
    record('SLO rules: loaded, evaluation healthy')
    dashboard=json.loads((ROOT/'infra/grafana/dashboards/day28.json').read_text())
    count=0
    for panel in dashboard['panels']:
        values=query(panel['targets'][0]['expr'])
        # No firing alerts is a legitimate empty result, never fill it with fake data.
        if panel['title']=='Alerts firing':continue
        real=[v for v in values if v.get('value',[None,'NaN'])[1] not in ('NaN','+Inf','-Inf')]
        if real:count+=1
        record(f'Panel {panel["title"]}: {"samples present" if real else "NO FINITE DATA"}')
    assert count>=12,f'Only {count} panels have real data; exercise agent/tools first'
    auth=base64.b64encode((E['LANGFUSE_PUBLIC_KEY']+':'+E['LANGFUSE_SECRET_KEY']).encode()).decode()
    def lf(path):
        req=urllib.request.Request('http://127.0.0.1:28109'+path,headers={'Authorization':'Basic '+auth})
        with urllib.request.urlopen(req,timeout=30) as r:return json.load(r)
    traces=lf('/api/public/traces?limit=100')['data']
    agents=[t for t in traces if t.get('name')=='agent-chat' and ':' in str(t.get('sessionId',''))]
    assert agents,'No agent-chat with <user>:<thread> sessionId'
    assert any('litellm' in t.get('name','').lower() for t in traces),'No LiteLLM trace'
    assert any(any(o.get('name','').startswith('tool:') for o in lf('/api/public/traces/'+urllib.parse.quote(t['id']))['observations']) for t in agents),'No tool span in agent-chat traces'
    record('Langfuse: agent-chat, sessionId, tool span and LiteLLM trace present')
def drill():
    cp6()
    def firing():return any(a['labels'].get('alertname')=='ScrapeDown' and a['labels'].get('job')=='pipeline' and a['state']=='firing' for a in request(P+'/api/v1/alerts')['data']['alerts'])
    def wait_for(expected,seconds):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if firing()==expected:return
            time.sleep(5)
        raise AssertionError('ScrapeDown did not '+('fire' if expected else 'resolve'))
    try:
        compose('stop','pipeline');wait_for(True,180)
        record('Stopped pipeline: ScrapeDown FIRING')
    finally:
        compose('up','-d','--wait','--wait-timeout','180','pipeline')
    wait_for(False,90);record('Restarted pipeline: ScrapeDown RESOLVED')

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('checkpoint',choices=['cp1','cp6','alert-drill']);args=parser.parse_args()
    try:
        {'cp1':cp1,'cp6':cp6,'alert-drill':drill}[args.checkpoint]()
    except Exception as ex:
        record('FAILED: '+type(ex).__name__+' (credential-bearing details suppressed)')
        raise SystemExit(1)
    finally:
        (ROOT / ('evidence/cp1-core.txt' if args.checkpoint == 'cp1' else f'evidence/{args.checkpoint}-live.txt')).write_text(time.strftime('%Y-%m-%d %H:%M:%S %z')+'\n'+'\n'.join(LOG)+'\n')
