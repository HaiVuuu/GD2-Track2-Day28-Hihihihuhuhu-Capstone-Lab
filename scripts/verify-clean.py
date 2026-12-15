"""CP7: clean Git clone + unused volume namespace; preserve previous lab volumes."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import time
from day28 import ROOT, compose, private_write, read_env

stamp=time.strftime('%Y%m%d-%H%M%S')
prefix='vin-day28-cp7-'+stamp
checkout=ROOT/'.work'/('cp7-checkout-'+stamp)
log=[]
phase='prepare'
def record(line):
    log.append(line)
    print(line,flush=True)
    (ROOT/'evidence/cp7-clean.txt').write_text('\n'.join(log)+'\n')
def run(*args):
    subprocess.run(args,cwd=checkout,check=True)
try:
    revision=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    record('Started: '+time.strftime('%Y-%m-%d %H:%M:%S %z'))
    record('Source commit: '+revision)
    record('Fresh volume prefix: '+prefix)
    volumes=subprocess.check_output(['docker','volume','ls','--format','{{.Name}}'],text=True).splitlines()
    assert not any(v.startswith(prefix+'_') for v in volumes),'Fresh namespace already exists'
    record('Verified: no volume in this namespace existed before startup')
    subprocess.run(['git','clone','--quiet','--no-hardlinks',str(ROOT),str(checkout)],check=True)
    assert subprocess.check_output(['git','status','--porcelain'],cwd=checkout,text=True).strip()==''
    record('Verified: clean local Git clone; model/download and Docker image cache reused')
    for filename in ['.env','.llm.env']:
        private_write(checkout/filename,(ROOT/filename).read_text())
    env=read_env(checkout/'.env');env['DAY28_VOLUME_PREFIX']=prefix
    private_write(checkout/'.env',''.join(f'{k}={v}\n' for k,v in env.items()))
    (checkout/'models').symlink_to(ROOT/'models',target_is_directory=True)
    (checkout/'.venv').symlink_to(ROOT/'.venv',target_is_directory=True)
    phase='stop previous stack';compose('stop','--timeout','15')
    phase='make up';run('make','up');record('PASS: make up on fresh volumes (includes data bootstrap)')
    phase='make verify';run('make','verify');record('PASS: make verify after clean startup')
    phase='make test-three';run('make','test-three');record('PASS: 3 consecutive complete acceptance runs')
    # Keep the successful volume namespace as the active configuration in the main checkout.
    active=read_env(ROOT/'.env');active['DAY28_VOLUME_PREFIX']=prefix
    private_write(ROOT/'.env',''.join(f'{k}={v}\n' for k,v in active.items()))
    record('Previous volume namespace preserved; active namespace recorded privately in main .env')
    record('PASS CP7; completed: '+time.strftime('%Y-%m-%d %H:%M:%S %z'))
except Exception as exc:
    record('FAILED at '+phase+': '+type(exc).__name__+' (details in private execution log)')
    raise SystemExit(1)
finally:
    if (checkout/'evidence').exists():
        for path in (checkout/'evidence').glob('acceptance-'+stamp[:8]+'*.txt'):
            if path.name not in {p.name for p in (ROOT/'evidence').glob('acceptance-*.txt')}:
                shutil.copy2(path,ROOT/'evidence'/path.name)
        bootstrap=checkout/'evidence/cp2-cp3-bootstrap.txt'
        if bootstrap.exists():shutil.copy2(bootstrap,ROOT/'evidence/cp7-bootstrap.txt')
