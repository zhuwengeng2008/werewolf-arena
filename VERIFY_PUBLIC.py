"""Read-only public archive audit + safe offline smoke. No API, no pip, no Git."""
from pathlib import Path
from hashlib import sha256
import json, os, subprocess, sys, tempfile
ROOT=Path(__file__).resolve().parent
M=json.loads((ROOT/'PUBLIC_MANIFEST.json').read_text(encoding='utf8'))
expected=M['files']
for rel,meta in expected.items():
    p=ROOT/rel
    if not p.is_file():raise SystemExit('MISSING: '+rel)
    digest=sha256(p.read_bytes()).hexdigest()
    if digest!=meta['sha256'] or p.stat().st_size!=meta['bytes']:
        raise SystemExit('MISMATCH: '+rel)
print('Public manifest:',len(expected),'files verified')
env=os.environ.copy()
env.update(PYTHONPATH=str(ROOT)+os.pathsep+str(ROOT/'v32'),PYTHONHASHSEED='0',PYTHONDONTWRITEBYTECODE='1')
subprocess.run([sys.executable,'-B','tools/audit_public_data.py'],cwd=ROOT,env=env,check=True)
subprocess.run([sys.executable,'-B','-m','unittest','discover','-s','tests_v33','-v'],cwd=ROOT,env=env,check=True)
with tempfile.TemporaryDirectory(prefix='arena-v33-public-') as tmp:
    p=Path(tmp)
    subprocess.run([sys.executable,'-B','-m','arena_strategy','plan','--seed','20261222','--count','1','--out',str(p/'plan.json')],cwd=ROOT,env=env,check=True)
    subprocess.run([sys.executable,'-B','-m','arena_strategy','gate','--report-dir','evidence/v33/bench','--out',str(p/'gate.json')],cwd=ROOT,env=env,check=True)
    subprocess.run([sys.executable,'-B','examples/run_local_game.py','--seed','20261222','--games','3','--out',str(p/'games.json')],cwd=ROOT,env=env,check=True)
    assert (p/'plan.json').is_file() and (p/'gate.json').is_file() and (p/'games.json').is_file()
    print('Plan generated; Gate status:',json.loads((p/'gate.json').read_text(encoding='utf8'))['status'])
print('PUBLIC DERIVATIVE OFFLINE CHECK PASSED (not original historical VERIFY_V33.py)')
