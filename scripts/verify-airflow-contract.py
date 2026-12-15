"""CP3: prove contract failure blocks publish in real Airflow, then restore data."""
import json
import re
import subprocess
import time
from datetime import datetime,timezone
from day28 import ROOT,read_env,request,compose
E=read_env(ROOT/'.env');lines=[]
def record(s):lines.append(s);print(s,flush=True)
def sql(query):
 return compose('exec','-T','postgres','psql','-v','ON_ERROR_STOP=1','-U','postgres','-d','capstone','-Atc',query,capture=True).stdout.strip()
def airflow_sql(query):
 return compose('exec','-T','postgres','psql','-v','ON_ERROR_STOP=1','-U','postgres','-d','airflow','-Atc',query,capture=True).stdout.strip()
def trigger(run):
 compose('exec','-T','airflow-scheduler','airflow','dags','trigger','cdc_pipeline','--run-id',run,capture=True)
def publication():return request('http://127.0.0.1:28116/publication',E['PIPELINE_TOKEN'])['gold_version']
def check():
 row=json.loads(sql("SELECT row_to_json(t) FROM (SELECT id,credit_vnd FROM crm.accounts WHERE segment='mid' AND status='active' ORDER BY id LIMIT 1) t;"))
 account=row['id'];assert re.fullmatch(r'C-\d+',account)
 old=row['credit_vnd'];version=publication();stamp=int(time.time());start=datetime.now(timezone.utc).isoformat();run=f'cp3-contract-{stamp}'
 try:
  sql(f"UPDATE crm.accounts SET credit_vnd=9000000000,updated_at=now() WHERE id='{account}';")
  time.sleep(6);trigger(run)
  deadline=time.monotonic()+300;failed_run=''
  while time.monotonic()<deadline:
   failed_run=airflow_sql("SELECT coalesce((SELECT run_id FROM task_instance WHERE dag_id='cdc_pipeline' AND task_id='contract_check' AND state='failed' AND start_date>='"+start+"' ORDER BY start_date DESC LIMIT 1),'');")
   if failed_run:
    assert re.fullmatch(r'[A-Za-z0-9_:+.\-]+',failed_run)
    states=json.loads(airflow_sql("SELECT json_object_agg(task_id,state) FROM task_instance WHERE dag_id='cdc_pipeline' AND run_id='"+failed_run+"';"))
    if states.get('silver_to_gold')=='upstream_failed' and states.get('publish')=='upstream_failed':break
   time.sleep(5)
  else:raise AssertionError('Airflow contract failure/downstream states not observed')
  assert publication()==version,'Gold changed after contract failure'
  record('Failure run: '+failed_run);record('Task states: '+json.dumps(states));record('Gold preserved at version '+str(version))
 finally:
  sql(f"UPDATE crm.accounts SET credit_vnd={old},updated_at=now() WHERE id='{account}';")
  time.sleep(6);recovery=f'cp3-recovery-{stamp}';trigger(recovery)
  deadline=time.monotonic()+300
  while time.monotonic()<deadline:
   state=airflow_sql("SELECT state FROM dag_run WHERE dag_id='cdc_pipeline' AND run_id='"+recovery+"';")
   if state=='success':break
   time.sleep(5)
  else:raise AssertionError('Recovery DAG did not turn green')
  facts=request('http://127.0.0.1:28116/facts/'+account,E['PIPELINE_TOKEN']);assert facts['credit_vnd']==old
  record('Recovery run: '+recovery+' success; original credit restored')
 record('PASS: actual Airflow contract failure -> upstream_failed publish -> Gold held -> recovery green')
if __name__=='__main__':
 try:check()
 except Exception as ex:record('FAILED: '+type(ex).__name__+'; sensitive details omitted');raise SystemExit(1)
 finally:(ROOT/'evidence/cp3-airflow-local.txt').write_text(time.strftime('%Y-%m-%d %H:%M:%S %z')+'\n'+'\n'.join(lines)+'\n')
