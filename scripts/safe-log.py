"""Print a tail of a local log with configured credentials removed."""
import re
import sys
from pathlib import Path
from day28 import ROOT, SECRET_NAMES, read_env
text=Path(sys.argv[1]).read_text(errors='replace')
values=read_env(ROOT/'.env')|read_env(ROOT/'.llm.env')
for k,v in sorted(values.items(),key=lambda x:len(x[1]),reverse=True):
    if v and (k in SECRET_NAMES or any(s in k for s in ['KEY','TOKEN','PASSWORD','SECRET'])):text=text.replace(v,'[REDACTED]')
text=re.sub(r'Bearer\s+[A-Za-z0-9._-]+','Bearer [REDACTED]',text,flags=re.I)
text=re.sub(r'(?i)(postgres(?:ql)?(?:\+\w+)?://[^:/\s]+:)[^@\s]+@',r'\1[REDACTED]@',text)
print('\n'.join(text.splitlines()[-int(sys.argv[2] if len(sys.argv)>2 else 45):]))
