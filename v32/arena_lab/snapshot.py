"""Read-only Git export of trusted Agent versions; local LFS verification."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tempfile


def export(repo,revision,destination):
    repo=Path(repo).resolve();dest=Path(destination).resolve()
    if dest.exists():raise ValueError('snapshot destination already exists')
    if not revision or revision.startswith('-'):raise ValueError('invalid Git revision')
    def git(*args):return subprocess.check_output(['git','-C',str(repo),*args])
    tree=git('rev-parse',revision+'^{tree}').decode().strip()
    common=Path(git('rev-parse','--git-common-dir').decode().strip())
    if not common.is_absolute():common=repo/common
    entries=[]
    for item in git('ls-tree','-r','-z',tree).split(b'\0'):
        if not item:continue
        meta,rawpath=item.split(b'\t',1);mode,kind,oid=meta.decode().split();name=rawpath.decode('utf-8');path=PurePosixPath(name)
        if not (name.startswith('werewolf/') or name=='requirements.txt'):continue
        if path.is_absolute() or '..' in path.parts or mode not in ('100644','100755') or kind!='blob':raise ValueError('unsupported tracked file: '+name)
        entries.append((name,mode,oid))
    if not any(name=='werewolf/app.py' for name,_,_ in entries):raise ValueError('Agent app.py not present in selected tree')
    dest.parent.mkdir(parents=True,exist_ok=True);stage=Path(tempfile.mkdtemp(prefix='.arena-snapshot-',dir=str(dest.parent)));files={}
    try:
        for name,mode,oid in entries:
            blob=git('cat-file','blob',oid)
            if hashlib.sha1(f'blob {len(blob)}\0'.encode()+blob).hexdigest()!=oid:raise ValueError('Git blob verification failed')
            data=blob; lfs=None
            if blob.startswith(b'version https://git-lfs.github.com/spec/v1'):
                lines=blob.decode().splitlines();sha=next(x.split('sha256:')[1] for x in lines if x.startswith('oid sha256:'));size=int(next(x.split()[1] for x in lines if x.startswith('size ')))
                if len(sha)!=64 or any(x not in '0123456789abcdef' for x in sha):raise ValueError('invalid LFS pointer')
                options=[repo/name,common/'lfs'/'objects'/sha[:2]/sha[2:4]/sha]
                for p in options:
                    if p.is_file():
                        payload=p.read_bytes()
                        if len(payload)==size and hashlib.sha256(payload).hexdigest()==sha:data=payload;lfs=sha;break
                if not lfs:raise ValueError('missing local LFS object '+name)
            path=stage/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
            if os.name!='nt':path.chmod(0o755 if mode=='100755' else 0o644)
            files[name]={'git_blob':oid,'mode':mode,'sha256':hashlib.sha256(data).hexdigest(),'lfs_sha256':lfs}
        manifest={'git_tree':tree,'scope':'tracked werewolf/ and requirements.txt; no checkout or network','files':files}
        (stage/'SNAPSHOT_MANIFEST.json').write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
        if dest.exists():raise ValueError('destination created during export')
        stage.rename(dest);return manifest
    except BaseException:
        shutil.rmtree(stage);raise
