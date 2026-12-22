"""Export audited legal prefixes separately from labels. Simulated, NOT field calibration."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import shutil
from .__main__ import audit_game, digest, VERSION
from .external_sources import file_sha

def games(report):
    kind=report['kind']
    if kind=='heterogeneous-mix':yield from report['rows']
    elif kind=='heterogeneous-crossover':
        for pair in report['rows']:yield from pair
    elif kind=='heterogeneous-paired':
        for row in report['rows']:yield row['B'];yield row['A']
    else:raise ValueError('unsupported local report; platform replay is not a legal private view')

def export(report_path,out):
    report_path=Path(report_path);out=Path(out)
    if out.exists():raise ValueError('dataset destination exists')
    data=json.loads(report_path.read_text(encoding='utf-8'));meta=data['metadata']
    if meta['version']!=VERSION:raise ValueError('unsupported version')
    source=file_sha(report_path);counts=Counter();group_counts=Counter();seen={}
    out.mkdir(parents=True,exist_ok=False)
    try:
        with (out/'observations.jsonl').open('x',encoding='utf-8') as obs,(out/'labels.jsonl').open('x',encoding='utf-8') as labels:
            for gi,r in enumerate(games(data)):
                if r['invalid']:raise ValueError('dataset excludes invalid games by rejecting whole report')
                samples=[];audit_game(r,collect=samples)
                # Same seed across arms -> one split. Hashing is deterministic, not a fresh blind holdout.
                group=digest(['arena-v32-seed-group',r['seed']]);bucket=int(group[:8],16)%10
                split='fit' if bucket<6 else 'validation' if bucket<8 else 'holdout'
                if group not in seen:group_counts[split]+=1;seen[group]=split
                for ai,(view,event,trace) in enumerate(samples):
                    sid=digest([source,gi,ai]);s=event['seat'];role=view['role']
                    o={'sample_id':sid,'view':view};l={'sample_id':sid,'group_id':group,'split':split,'policy':r['assignment'][s],'action':event['result'],'faction_win':(role=='wolf')==(r['winner']=='wolf'),'hidden_roles':r['roles']}
                    obs.write(json.dumps(o,ensure_ascii=False,separators=(',',':'))+'\n');labels.write(json.dumps(l,ensure_ascii=False,separators=(',',':'))+'\n');counts[split]+=1
        summary={'kind':'synthetic-legal-prefix-dataset','source_sha256':source,'source_meta':meta,'counts':dict(counts),'seed_groups':dict(group_counts),'files':{n:file_sha(out/n) for n in ('observations.jsonl','labels.jsonl')},'limits':'Use only view as model input. IDs, split, policy, action, faction_win and hidden roles are offline metadata/labels. Split by seed, not individual actions; not calibrated live opponents.'}
        (out/'manifest.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');return summary
    except BaseException:shutil.rmtree(out);raise

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',required=True);p.add_argument('--output-dir',required=True);a=p.parse_args();print(json.dumps(export(a.report,a.output_dir)['counts']))
if __name__=='__main__':main()
