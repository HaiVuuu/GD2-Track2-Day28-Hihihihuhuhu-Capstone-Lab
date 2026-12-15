"""Offline topology, contracts and repository secret scan. No external packages."""
import json
from pathlib import Path
import re
import subprocess
import sys

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'scripts'))

def load(path):return json.loads((root/path).read_text())
d=load('docker-compose.yml');services=d['services']
assert len(services)==23 and sum(s.get('restart')!='no' for s in services.values())==22
assert set(d['networks'])=={'core-net','agents-net','obs-net','sandbox-net','models'}
assert d['networks']['models']['internal'] and d['networks']['sandbox-net']['internal']
for name,s in services.items():
 assert s.get('mem_limit'),f'{name}: RAM limit missing'
 assert s.get('healthcheck') or name=='register-cdc',f'{name}: readiness missing'
 for p in s.get('ports',[]):
  ip,port,_=p.split(':');assert ip=='127.0.0.1' and 28101<=int(port)<=28116
 if 'build' in s:
  path=root/s['build']['context']/s['build']['dockerfile']
  assert path.exists(), f'Missing build file: {path.relative_to(root)}'
 for mount in s.get('volumes', []):
  source = mount.split(':', 1)[0]
  # Downloaded model files are validated by preflight, not the offline CI check.
  if source.startswith('./') and source != './models' and not source.startswith('./models/'):
   assert (root/source).exists(), f'{name}: missing bind mount {source}'
assert set(services['vllm-embedding']['networks'])=={'models'}
assert set(n for n,s in services.items() if 'models' in s['networks'])=={'litellm','vllm-embedding'}
p=load('infra/prometheus/prometheus.yml');assert len(p['scrape_configs'])==10
assert next(s for s in p['scrape_configs'] if s['job_name']=='litellm')['metrics_path']=='/metrics/'
assert len(load('infra/grafana/dashboards/day28.json')['panels'])>=12
assert 'day28_pipeline_published_seconds' not in json.dumps(load('infra/prometheus/slo.yaml'))
# Scan versioned and new nonignored files, print paths only, never matching secrets.
files=subprocess.run(['git','ls-files','--cached','--others','--exclude-standard','-z'],cwd=root,check=True,stdout=subprocess.PIPE).stdout.decode().split('\0')
patterns=[re.compile(r'sk-(?:proj-|or-v1-|ant-)[A-Za-z0-9_-]{20,}'),re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'),re.compile(r'eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}')]
private={}
for fn in ['.env','.llm.env']:
 path=root/fn
 if path.exists():
  for line in path.read_text().splitlines():
   if '=' in line and not line.startswith('#'):
    k,v=line.split('=',1)
    if len(v)>=24 and any(marker in k for marker in ('KEY','TOKEN','PASSWORD','SECRET','SALT','ENCRYPTION')):private[k]=v
bad=[]
for filename in set(files):
 path=root/filename
 if not filename or not path.is_file():continue
 try:text=path.read_text()
 except UnicodeError:continue
 if any(p.search(text) for p in patterns) or any(v in text for v in private.values()):bad.append(filename)
assert not bad,'Possible secrets in: '+', '.join(bad)
print('PASS: topology, localhost ports, RAM/readiness, model isolation, 10 scrapes, dashboard, heartbeat SLO, secret scan')
