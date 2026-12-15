"""Scan historical tracked text for key formats and current configured secrets; print paths only."""
from pathlib import Path
import re
import subprocess
from day28 import ROOT, read_env, SECRET_NAMES

keys=read_env(ROOT/'.env')|read_env(ROOT/'.llm.env')
values=[v.encode() for k,v in keys.items() if len(v)>=20 and (k in SECRET_NAMES or any(x in k for x in ('KEY','TOKEN','PASSWORD','SECRET')))]
pattern=re.compile(rb'sk-(?:proj-|or-v1-|ant-)[A-Za-z0-9_-]{20,}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----')
objects=subprocess.check_output(['git','rev-list','--objects','--all'],cwd=ROOT).splitlines()
found=[];count=0
for line in objects:
    parts=line.split(b' ',1)
    if len(parts)<2:continue
    sha,path=parts
    kind=subprocess.check_output(['git','cat-file','-t',sha.decode()],cwd=ROOT).strip()
    if kind!=b'blob':continue
    blob=subprocess.check_output(['git','cat-file','blob',sha.decode()],cwd=ROOT)
    count+=1
    if pattern.search(blob) or any(value in blob for value in values):found.append(path.decode(errors='replace'))
revision=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
text=f'Reachable history at HEAD: {revision}\nScanned {count} historical blobs.\n'
text+='FAIL: inspect possible secrets at these paths (values omitted): '+', '.join(sorted(set(found))) if found else 'PASS: no configured secrets or recognized provider/private keys found in reachable Git history.'
(ROOT/'evidence/secret-history.txt').write_text(text+'\n')
print(text)
raise SystemExit(bool(found))
