"""Persist observed per-service resources and virtual-key spend; never credentials."""
import json
import subprocess
import time
from day28 import ROOT, compose, read_env, request

stamp=time.strftime('%Y-%m-%d %H:%M:%S %z')
ids=compose('ps','-q',capture=True).stdout.split()
assert len(ids)==22, f'Expected 22 running services, got {len(ids)}'
metadata=json.loads(subprocess.check_output(['docker','inspect',*ids],text=True))
service_by_name={x['Name'].lstrip('/'):x['Config']['Labels']['com.docker.compose.service'] for x in metadata}
stats=subprocess.check_output(['docker','stats','--no-stream','--format','{{json .}}',*ids],text=True)
rows=[]
for line in stats.splitlines():
    item=json.loads(line)
    rows.append({'service':service_by_name[item['Name']],'memory':item['MemUsage'],'cpu':item['CPUPerc']})
rows.sort(key=lambda x:x['service'])
def mib(s):
    n,u=s.split(' ',1) if ' ' in s else (None,None)
    import re
    match=re.fullmatch(r'([\d.]+)([A-Za-z]+)',s.strip())
    assert match,s
    return float(match[1])*{'B':1/1024**2,'KiB':1/1024,'MiB':1,'GiB':1024}[match[2]]
total=sum(mib(r['memory'].split(' / ')[0]) for r in rows)
e=read_env(ROOT/'.env')
login=request('http://127.0.0.1:28101/auth/login',data={'username':'analyst','password':e['ANALYST_PASSWORD']})
probe=request('http://127.0.0.1:28101/sandbox/probe',login['access_token'])
cost=[]
for name in ['AGENT_LITELLM_KEY','RESEARCH_LITELLM_KEY','EMBED_LITELLM_KEY']:
    info=request('http://127.0.0.1:28108/key/info',e[name])['info']
    cost.append({'key_alias':name,'max_budget_usd':info['max_budget'],'spend_usd':info.get('spend',0)})
summary={'timestamp':stamp,'services':rows,'memory_mib_sum':round(total,2),'virtual_keys':cost,'spend_usd_sum':sum(float(r['spend_usd'] or 0) for r in cost),'docker_memory_bytes':int(subprocess.check_output(['docker','info','--format','{{.MemTotal}}'],text=True)),'sandbox_probe':probe,'health':{x['Config']['Labels']['com.docker.compose.service']:x['State'].get('Health',{}).get('Status') for x in metadata},'oom_killed':any(x['State']['OOMKilled'] for x in metadata)}
(ROOT/'evidence/platform-runtime-summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
print(f'Observed {len(rows)} services; RAM {total/1024:.2f} GiB; gateway estimated spend USD {summary["spend_usd_sum"]:.6f}')
