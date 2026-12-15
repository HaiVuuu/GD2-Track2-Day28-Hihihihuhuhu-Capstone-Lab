#!/usr/bin/env python3
"""Day28 lifecycle and evidence. Never print credentials or raw HTTP bodies."""
from __future__ import annotations
import argparse
import base64
import json
import os
from pathlib import Path
import platform
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(line_buffering=True)
SECRET_NAMES = '''PG_ADMIN_PASSWORD CDC_PASSWORD INGEST_DB_PASSWORD APP_DB_PASSWORD AIRFLOW_DB_PASSWORD LITELLM_DB_PASSWORD LANGFUSE_DB_PASSWORD AGENT_DB_PASSWORD MINIO_ROOT_PASSWORD QDRANT_API_KEY LITELLM_MASTER_KEY JWT_SECRET PIPELINE_TOKEN SANDBOX_TOKEN A2A_TOKEN ANALYST_PASSWORD VIEWER_PASSWORD REDIS_PASSWORD CLICKHOUSE_PASSWORD GRAFANA_ADMIN_PASSWORD LANGFUSE_NEXTAUTH_SECRET LANGFUSE_SALT LANGFUSE_ENCRYPTION_KEY LANGFUSE_PUBLIC_KEY LANGFUSE_SECRET_KEY LANGFUSE_ADMIN_PASSWORD AIRFLOW_FERNET_KEY AIRFLOW_WEB_SECRET AIRFLOW_ADMIN_PASSWORD AGENT_LITELLM_KEY RESEARCH_LITELLM_KEY EMBED_LITELLM_KEY'''.split()
PROFILES = os.environ.get('PROFILES', 'core data agents observability').split()

def read_env(path):
    result = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip() and not line.lstrip().startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                result[k.strip()] = v.strip().strip('\"\'')
    return result

def private_write(path, text):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as out:
        out.write(text)
    path.chmod(0o600)

def init_env():
    old = read_env(ROOT / '.env')
    for name in SECRET_NAMES:
        if not old.get(name):
            value = secrets.token_hex(32)
            if name == 'AIRFLOW_FERNET_KEY':
                value = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
            if name.endswith('LITELLM_KEY') or name == 'LITELLM_MASTER_KEY':
                value = 'sk-' + value
            if name == 'LANGFUSE_PUBLIC_KEY': value = 'pk-lf-' + value
            if name == 'LANGFUSE_SECRET_KEY': value = 'sk-lf-' + value
            old[name] = value
    old.setdefault('AIRFLOW_SECRET_KEY', old['AIRFLOW_WEB_SECRET'])
    old.setdefault('PIPELINE_LITELLM_KEY', old['EMBED_LITELLM_KEY'])
    private_write(ROOT / '.env', ''.join(f'{k}={v}\n' for k, v in old.items()))
    llm = ROOT / '.llm.env'
    if not llm.exists():
        private_write(llm, '# Only LiteLLM reads this file. Set provider/model and actual USD/token prices.\nLLM_MODEL=openai/gpt-4o-mini\nLLM_API_KEY=\nLLM_INPUT_COST=\nLLM_OUTPUT_COST=\n')
    else: llm.chmod(0o600)
    target = ROOT / '.work/prometheus-secrets'
    target.mkdir(parents=True, exist_ok=True)
    (ROOT / '.work').chmod(0o700)
    # Prometheus runs as nobody; parent is traversable only inside its read-only bind.
    for filename, key in [('litellm-key', 'LITELLM_MASTER_KEY'), ('qdrant-key', 'QDRANT_API_KEY')]:
        private_write(target / filename, old[key])
        (target / filename).chmod(0o644)
    config = json.loads((ROOT / 'infra/litellm/config.yaml').read_text())
    llm_env = read_env(llm)
    info = config['model_list'][0]['model_info']
    for field, name in [('input_cost_per_token', 'LLM_INPUT_COST'), ('output_cost_per_token', 'LLM_OUTPUT_COST')]:
        try: info[field] = float(llm_env.get(name, '') or 0)
        except ValueError: raise RuntimeError(f'{name} must be numeric USD/token')
    (ROOT / '.work/litellm-config.json').write_text(json.dumps(config))
    print('Environment ready; existing credentials preserved (.env/.llm.env mode 600).')

def compose(*args, capture=False):
    cmd = ['docker', 'compose', '-f', 'docker-compose.yml']
    if platform.machine().lower() in {'arm64', 'aarch64'}:
        cmd += ['-f', 'docker-compose.arm64.yml']
    for p in PROFILES: cmd += ['--profile', p]
    return subprocess.run(cmd + list(args), check=True, text=True,
                          stdout=subprocess.PIPE if capture else None,
                          stderr=subprocess.PIPE if capture else None)

def request(url, key=None, data=None, method=None, header='Authorization'):
    headers = {}
    if key: headers[header] = ('Bearer ' if header == 'Authorization' else '') + key
    if data is not None: headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(url, data=None if data is None else json.dumps(data).encode(), headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=60) as r:
        body = r.read()
        if not body: return {}
        try: return json.loads(body)
        except json.JSONDecodeError: return body.decode('utf-8', errors='replace')

def preflight():
    errors = []
    for key in SECRET_NAMES:
        if len(read_env(ROOT / '.env').get(key, '')) < 24: errors.append(f'Unset/short secret: {key}')
    if 'data' in PROFILES:
        for path in ['services/pipeline/Dockerfile', 'airflow/dags/cdc_pipeline.py', 'airflow/dags/docs_pipeline.py', 'postgres/init/10-schema.sql', 'seed/out/seed.sql', 'seed/out/docs.json']:
            if not (ROOT / path).exists(): errors.append(f'Missing Data deliverable: {path} (Hung)')
        if not list((ROOT / 'infra/postgres/init').glob('*data*')):
            errors.append('Missing Data SQL/schema/seed: add *data* init script after 00-platform.sh (Hung)')
    if 'core' in PROFILES:
        if not (ROOT / 'models/embed/config.json').exists(): errors.append('Missing model: run make models')
        llm = read_env(ROOT / '.llm.env')
        for k in ['LLM_MODEL', 'LLM_API_KEY', 'LLM_INPUT_COST', 'LLM_OUTPUT_COST']:
            if not llm.get(k): errors.append(f'Set {k} in .llm.env')
        for k in ['LLM_INPUT_COST', 'LLM_OUTPUT_COST']:
            try:
                if float(llm.get(k, '')) <= 0: raise ValueError()
            except ValueError: errors.append(f'{k} must be positive USD per token for the chosen provider')
    if errors: raise RuntimeError('\n'.join(errors))
    result = subprocess.run(['docker', 'info', '--format', '{{.MemTotal}}'], check=True, text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    if set(PROFILES) == {'core','data','agents','observability'} and int(result.stdout.strip()) < 12 * 1024**3 - 128 * 1024**2:
        raise RuntimeError('Docker RAM below 12 GiB; increase Docker Desktop memory before full integration')

def bootstrap():
    e = read_env(ROOT / '.env')
    deadline = time.monotonic() + 180
    while True:
        try:
            request('http://127.0.0.1:28108/health/readiness', e['LITELLM_MASTER_KEY'])
            break
        except (urllib.error.URLError, TimeoutError):
            if time.monotonic() >= deadline: raise RuntimeError('LiteLLM database readiness timed out')
            time.sleep(3)
    # ephemeral mc client, removed automatically; no extra permanent service.
    result = subprocess.run(['docker', 'run', '--rm', '--network', 'vin-day28_core-net',
        '-e', 'MC_HOST_day28=http://minio:' + e['MINIO_ROOT_PASSWORD'] + '@minio:9000',
        '--entrypoint', '/bin/sh', 'bitnamilegacy/minio-client:2025.4.16', '-c',
        'mc mb --ignore-existing day28/lake day28/artifacts day28/langfuse'],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if result.returncode: raise RuntimeError('MinIO bucket initialization failed (output suppressed to protect credentials)')
    for name, budget, models in [('AGENT_LITELLM_KEY', 1.0, ['llm', 'embed']), ('RESEARCH_LITELLM_KEY', .5, ['llm', 'embed']), ('EMBED_LITELLM_KEY', .1, ['embed'])]:
        # Lookup first: repeated make up must not reset spend/budget.
        try:
            request('http://127.0.0.1:28108/key/info', e[name])
        except urllib.error.HTTPError as ex:
            if ex.code not in (401, 403, 404): raise
            request('http://127.0.0.1:28108/key/generate', e['LITELLM_MASTER_KEY'],
                {'key': e[name], 'key_alias': name.lower(), 'models': models, 'max_budget': budget,
                 'object_permission': {'mcp_servers': ['mcp_data','mcp_knowledge','mcp_actions'] if name == 'AGENT_LITELLM_KEY' else []}})
        print(f'{name}: registered, budget USD {budget:.2f} (value hidden)')
    request('http://127.0.0.1:28107/readyz', e['QDRANT_API_KEY'], header='api-key')
    print('Buckets, authenticated Qdrant readiness and virtual keys verified.')

def up():
    init_env(); preflight()
    # Bootstrap before trace producers / Langfuse require initialized buckets.
    compose('up', '-d', '--build', '--wait', '--wait-timeout', '600', 'postgres', 'minio', 'qdrant', 'vllm-embedding', 'litellm')
    bootstrap()
    if 'agents' in PROFILES: subprocess.run(['docker','pull','python:3.11-slim'], check=True)
    if 'data' in PROFILES:
        compose('up', '-d', '--wait', '--wait-timeout', '300', 'kafka', 'connect')
        compose('run', '--rm', 'register-cdc')
    services = json.loads((ROOT / 'docker-compose.yml').read_text())['services']
    selected = [n for n,s in services.items() if n not in {'register-cdc','postgres','minio','qdrant','vllm-embedding','litellm'} and set(s['profiles']) & set(PROFILES)]
    compose('up', '-d', '--build', '--wait', '--wait-timeout', '900', *selected)
    if 'data' in PROFILES:
        subprocess.run([sys.executable, '-u', 'scripts/bootstrap-data.py'], check=True)

def verify():
    e = read_env(ROOT / '.env')
    checks = [('agent', 'http://127.0.0.1:28101/health'), ('pipeline', 'http://127.0.0.1:28116/health'), ('grafana', 'http://127.0.0.1:28105/api/health'), ('litellm', 'http://127.0.0.1:28108/health/liveliness')]
    for name, url in checks:
        request(url); print(name + ': healthy')
    targets = request('http://127.0.0.1:28106/api/v1/targets')['data']['activeTargets']
    assert len(targets) == 10 and all(t['health'] == 'up' for t in targets), 'Need exactly 10/10 scrape targets UP'
    print('Prometheus: 10/10 targets UP')
    rules = request('http://127.0.0.1:28106/api/v1/rules')['data']['groups']
    assert any(g['name'] == 'day28-slo' for g in rules), 'SLO rules missing'
    assert all(r.get('health') == 'ok' for g in rules for r in g['rules']), 'SLO rule evaluation error'
    request('http://127.0.0.1:28109/api/public/health')
    print('Langfuse health and SLO evaluation: OK. Inspect trace/panel evidence separately.')

def test(repeat=1):
    env = os.environ | read_env(ROOT / '.env')
    stamp = time.strftime('%Y%m%d-%H%M%S')
    for n in range(1, repeat+1):
        runid=f'{stamp}-{n}'
        secret_values = [v for k,v in (read_env(ROOT / '.env') | read_env(ROOT / '.llm.env')).items() if v and (k in SECRET_NAMES or 'KEY' in k)]
        prefix = 'diagnostic-acceptance' if env.get('ACCEPTANCE_CASES') else 'acceptance'
        out=ROOT / f'evidence/{prefix}-{runid}.txt'
        process = subprocess.Popen([sys.executable, '-u', 'tests/acceptance.py'], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        with out.open('w') as log:
            log.write('Run: '+runid+'\n')
            for line in process.stdout:
                for value in secret_values: line=line.replace(value,'[REDACTED]')
                log.write(line);log.flush()
                if line.startswith(('[PASS]', '[FAIL]', '=== ACCEPTANCE')): print(line.strip(),flush=True)
        result=process.wait()
        print(f'{out.relative_to(ROOT)}: exit {result}')
        if result: raise RuntimeError('Acceptance failed; inspect sanitized evidence')


def evidence():
    out = ['Timestamp: '+time.strftime('%Y-%m-%d %H:%M:%S %z'), 'Host: '+platform.platform(), 'CPU: '+platform.machine()]
    ids = compose('ps', '-q', capture=True).stdout.split()
    commands = [['docker','compose','ps','--all','--format','json']]
    if ids: commands.append(['docker','stats','--no-stream','--format','{{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}',*ids])
    else: out.append('No running project containers; no RAM measurement available.')
    for cmd in commands:
        p=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
        out += ['Command: '+' '.join(cmd), 'exit='+str(p.returncode),p.stdout]
    (ROOT/'evidence/platform-runtime.txt').write_text('\n'.join(out))
    print('Saved evidence/platform-runtime.txt (observed output only)')

if __name__ == '__main__':
    parser=argparse.ArgumentParser();parser.add_argument('action', choices=['init-env','preflight','up','bootstrap','verify','test','test-three','evidence','stop','status'])
    action=parser.parse_args().action
    try:
        {'init-env':init_env,'preflight':preflight,'up':up,'bootstrap':bootstrap,'verify':verify,'test':test,'test-three':lambda:test(3),'evidence':evidence,'stop':lambda:compose('stop'),'status':lambda:compose('ps','--all')}[action]()
    except (Exception, KeyboardInterrupt) as ex:
        # HTTP exceptions must never emit response bodies, keys, or database URLs.
        if isinstance(ex, RuntimeError): print(str(ex), file=sys.stderr)
        else: print(f'{type(ex).__name__}: operation failed; credential-bearing details suppressed',file=sys.stderr)
        sys.exit(1)
