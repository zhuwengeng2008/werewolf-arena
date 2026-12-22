"""V3.2 release preflight. No pip install, no Agent writes, no real API."""
import argparse,hashlib,json,os,re,subprocess,sys,unittest
from pathlib import Path
from tempfile import TemporaryDirectory
ROOT=Path(__file__).resolve().parent

def require(ok,msg):
    if not ok:raise RuntimeError(msg)

def main():
    p=argparse.ArgumentParser();p.add_argument('--archive',required=True);a=p.parse_args();os.chdir(ROOT)
    from arena_hetero.external_sources import file_sha,MANIFEST
    from arena_hetero.__main__ import lab_hash
    from arena_lab.__main__ import lab_digest,model
    from arena.modes import source_digest
    m=json.loads((ROOT/'MANIFEST.json').read_text(encoding='utf-8'));require(m['version']=='arena-lab-v3.2','manifest version')
    paths=[]
    for f in m['files']:
        rel=f['path'];require(re.fullmatch(r'[A-Za-z0-9_./-]+',rel) and all(x not in ('','.','..') for x in rel.split('/')),'unsafe manifest path')
        path=ROOT/rel;require(path.is_file() and not path.is_symlink(),'missing/unsafe '+rel);require(path.stat().st_size==f['bytes'] and file_sha(path)==f['sha256'],'file mismatch '+rel);paths.append(rel)
    require(len(set(paths))==len(paths),'duplicate manifest entries')
    actual={p.relative_to(ROOT).as_posix() for p in ROOT.rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc'}-{'MANIFEST.json'}
    require(actual==set(paths),'unexpected package files: '+str(sorted(actual-set(paths))[:5]))
    freeze=json.loads((ROOT/'evidence/v32/freeze.json').read_text(encoding='utf-8'))
    require(lab_hash()==m['lab_sha256']==freeze['lab_sha256'],'new source mismatch')
    require(all(file_sha(ROOT/p)==h for p,h in freeze['files'].items()),'freeze mismatch')
    old=json.loads((ROOT/'evidence/freeze.json').read_text(encoding='utf-8'))
    require(all(file_sha(ROOT/p)==h for p,h in old['files'].items()),'V3.1.1 source mismatch')
    require(source_digest()==old['legacy_digest']==m['legacy_digest'],'legacy digest mismatch')
    require(lab_digest()==old['lab_digest']==m['legacy_lab_digest'],'legacy Lab digest mismatch')
    archive=Path(a.archive).resolve();require(file_sha(archive)==json.loads(MANIFEST.read_text(encoding='utf-8'))['archive_sha256'],'external archive mismatch')
    require(os.environ.get('PYTHONHASHSEED')=='0','set PYTHONHASHSEED=0')
    require(sys.version_info>=(3,9),'Python 3.9+ required')
    from importlib.metadata import version
    require(version('werewolf-agent-build-sdk')=='0.0.4','SDK 0.0.4 required')
    import numpy, requests, fastapi, uvicorn, pydantic, openai
    # Actual imports and role smoke tests establish compatibility; do not invent a major-version restriction.
    sys.dont_write_bytecode=True;os.environ['ARENA_EXTERNAL_ARCHIVE']=str(archive)
    suite=unittest.defaultTestLoader.discover(str(ROOT/'tests'));require(suite.countTestCases()==60,'test count mismatch')
    r=unittest.TextTestRunner(verbosity=2).run(suite);require(r.wasSuccessful() and r.testsRun==60 and not r.skipped and not r.expectedFailures and not r.unexpectedSuccesses,'test failure/skip')
    for mode in ('l4','stress','l4-v31','stress-v31'):
        subprocess.run([sys.executable,'-m','arena_lab','smoke','--mode',mode],cwd=str(ROOT),check=True)
    with TemporaryDirectory(prefix='arena-v32-install-') as td:
        report=Path(td)/'smoke.json'
        subprocess.run([sys.executable,'-m','arena_hetero','smoke','--archive',str(archive),'--out',str(report),'--seed','1125000','--count','12'],cwd=str(ROOT),check=True)
        d=json.loads(report.read_text(encoding='utf-8'));require(d['summary']['games']==12 and not d['summary']['invalid'],'external smoke illegal')
        require(d['profile_metrics']['003-v25']['math_decisions']>0,'math path not exercised')
    print('ARENA LAB V3.2 VERIFY PASS')
if __name__=='__main__':main()
