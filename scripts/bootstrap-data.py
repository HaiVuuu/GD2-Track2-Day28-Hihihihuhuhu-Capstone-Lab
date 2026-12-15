"""Run all data steps once; idempotent, no LLM chat provider call."""
import json
import time
from urllib.error import HTTPError, URLError
from day28 import ROOT, read_env, request
E=read_env(ROOT/'.env')
lines=[]
try:
 deadline=time.monotonic()+120
 while True:
  try:request('http://127.0.0.1:28116/health');break
  except URLError:
   if time.monotonic()>deadline:raise
   time.sleep(2)
 for step in ['bronze','silver','contract','gold','publish','docs_bronze','docs_silver','docs_contract','docs_embed']:
  result=request('http://127.0.0.1:28116/steps/'+step,E['PIPELINE_TOKEN'],{'airflow_run_id':'integration-bootstrap'})
  summary={k:v for k,v in result.items() if k in ['changed','rows','gold_version','checks','accounts','embedded','points','quarantined']}
  text=step+': '+json.dumps(summary,ensure_ascii=False);lines.append(text);print(text,flush=True)
 lines.append('PASS: CDC -> Gold/serving and documents -> LiteLLM embed -> Qdrant initialized')
except HTTPError as ex:
 (ROOT/'.work/data-step-error.txt').write_text(ex.read().decode(errors='replace'))
 print('FAILED data step HTTP',ex.code,'(details in local sanitized-log workflow)');raise SystemExit(1)
finally:
 (ROOT/'evidence/cp2-cp3-bootstrap.txt').write_text(time.strftime('%Y-%m-%d %H:%M:%S %z')+'\n'+'\n'.join(lines)+'\n')
