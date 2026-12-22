"""Exact-byte extraction of reviewed dependency closures; never load pickle or git.
Only the specific user-supplied archive is supported. No remote code download.
"""
import hashlib
import json
from pathlib import Path
import zipfile
import ast

LAB=Path(__file__).resolve().parents[1]
MANIFEST=LAB/'config/external_sources.json'
PROFILES=('001','003','003-v25','004')

def sha(b):return hashlib.sha256(b).hexdigest()
def file_sha(p):
    h=hashlib.sha256()
    with open(p,'rb') as f:
        for b in iter(lambda:f.read(1<<20),b''):h.update(b)
    return h.hexdigest()

def prepare(archive,dest):
    m=json.loads(MANIFEST.read_text(encoding='utf-8')); archive=Path(archive).resolve();dest=Path(dest)
    if file_sha(archive)!=m['archive_sha256']:raise ValueError('unreviewed external archive SHA256')
    dest.mkdir(parents=True,exist_ok=False)
    with zipfile.ZipFile(archive) as z:
        if len(z.namelist())!=len(set(z.namelist())):raise ValueError('duplicate ZIP members')
        for code,profile in m['profiles'].items():
            for rel,entry in profile['files'].items():
                b=z.read(entry['member'])
                if len(b)!=entry['bytes'] or sha(b)!=entry['sha256']:raise ValueError('external source mismatch')
                if rel.endswith('.py'):ast.parse(b,filename=rel)
                p=dest/code/rel;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b)
    return m

def verify(root,code):
    root=Path(root);m=json.loads(MANIFEST.read_text(encoding='utf-8'))['profiles'][code.split('-')[0]]['files']
    actual={p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()}
    if actual!=set(m):raise ValueError('external closure mismatch')
    if any((root/p).is_symlink() or file_sha(root/p)!=x['sha256'] for p,x in m.items()):raise ValueError('external byte mismatch')
    return sha(json.dumps(m,sort_keys=True,separators=(',',':')).encode())
