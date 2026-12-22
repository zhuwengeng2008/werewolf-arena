"""Arena Lab V3.1.1 command line. No changes to `python -m arena`."""
import argparse
from dataclasses import asdict
import hashlib
import json
import os
import math
from pathlib import Path
import sys
from arena.game import SEATS, Referee
from arena.modes import source_digest
from . import VERSION
from . import corpus, benchmark, league, branch, snapshot
from .tactical import TacticalBot, lineup

ROOT=Path(__file__).resolve().parents[1]

def lab_digest():
    h=hashlib.sha256()
    for p in sorted(Path(__file__).resolve().parent.glob('*.py')):h.update(p.name.encode()+b'\0'+p.read_bytes().replace(b'\r\n',b'\n')+b'\0')
    return h.hexdigest()

def write(path,data):
    p=Path(path);p.parent.mkdir(parents=True,exist_ok=True)
    # Exclusive create: failed experiments must never overwrite prior evidence.
    with p.open('x',encoding='utf-8') as f:json.dump(data,f,ensure_ascii=False,indent=2);f.write('\n')

def model(path):
    if not path:return {}
    d=json.loads(Path(path).read_text(encoding='utf-8'))
    if d.get('schema')!=1 or not isinstance(d.get('rates'),dict):raise ValueError('unknown model schema')
    for key,row in d['rates'].items():
        k,n=row['k'],row['n'];mean=row['mean']
        if type(k)!=int or type(n)!=int or not 0<=k<=n or type(mean) not in (int,float) or not math.isfinite(mean) or abs(mean-(k+1)/(n+2))>1e-12:raise ValueError('invalid empirical rate '+key)
    return d

def common(p):
    p.add_argument('--model',default=str(ROOT/'config'/'field_model.json'))
    p.add_argument('--mode',choices=('l4','stress','l4-v31','stress-v31'),default='l4')

def seeds(p,default=12):
    p.add_argument('--seed',type=int,default=980000);p.add_argument('--seeds',type=int,default=default)

def versions(p):
    p.add_argument('--a-root',required=True);p.add_argument('--b-root',required=True)
    p.add_argument('--python',default=sys.executable);p.add_argument('--timeout',type=float,default=30)
    p.add_argument('--answers',choices=('mixed','timely','empty','timeout'),default='mixed');p.add_argument('--report',required=True)

def main():
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('corpus');p.add_argument('--input',required=True);p.add_argument('--output-dir',required=True)
    p=sub.add_parser('field-audit');p.add_argument('--input',required=True);p.add_argument('--model',default=str(ROOT/'config'/'field_model.json'));p.add_argument('--mode',choices=('l4','stress','l4-v31','stress-v31'),default='l4-v31');p.add_argument('--report',required=True)
    p=sub.add_parser('play');common(p);p.add_argument('--seed',type=int,default=980000);p.add_argument('--agent-root',action='append',default=[],metavar='SEAT=PATH');p.add_argument('--python',default=sys.executable);p.add_argument('--answer',choices=('timely','empty','timeout'),default='empty');p.add_argument('--replay',required=True)
    p=sub.add_parser('bot-compare');common(p);seeds(p,100);p.add_argument('--report',required=True)
    p=sub.add_parser('duel');seeds(p);versions(p);p.add_argument('--model',default=str(ROOT/'config'/'field_model.json'))
    p=sub.add_parser('paired');seeds(p,4);versions(p);common(p);p.add_argument('--group',choices=('rotate','good-team','wolf-team'),default='rotate')
    p=sub.add_parser('fork');common(p);p.add_argument('--replay',required=True);p.add_argument('--ordinal',type=int,required=True);p.add_argument('--target',required=True);p.add_argument('--report',required=True)
    p=sub.add_parser('snapshot');p.add_argument('--repo',required=True);p.add_argument('--revision',required=True);p.add_argument('--output',required=True)
    p=sub.add_parser('smoke');common(p)
    a=parser.parse_args()
    try:
        if a.command=='snapshot':
            data=snapshot.export(a.repo,a.revision,a.output);print('SNAPSHOT PASS',data['git_tree']);return
        if a.command=='corpus':
            rooms=corpus.load_rooms(a.input);m=corpus.fit(rooms);out=Path(a.output_dir)
            if out.exists():raise ValueError('output directory already exists')
            out.mkdir(parents=True);write(out/'field_model.json',m);write(out/'field_report.json',corpus.report(rooms,m));print('CORPUS PASS',len(rooms));return
        m=model(a.model);meta={'lab_version':VERSION,'lab_digest':lab_digest(),'python':sys.version.split()[0],'hashseed':os.environ.get('PYTHONHASHSEED'),'legacy_digest':source_digest(),'model_sha256':hashlib.sha256(json.dumps(m,sort_keys=True,separators=(',',':')).encode()).hexdigest()}
        if a.command=='smoke':
            for seed in range(980000,980012):
                bots={s:TacticalBot(style,seed,s,m,contextual=a.mode.endswith('-v31')) for s,style in lineup(seed,a.mode).items()};r=Referee(seed,bots,True).run()
                if r['invalid']:raise RuntimeError('smoke illegal action')
            print('ARENA LAB SMOKE PASS',meta);return
        if a.command=='field-audit':data=benchmark.field_audit(corpus.load_rooms(a.input),m,a.mode);path=a.report
        elif a.command=='play':
            roots={}
            for item in a.agent_root:
                s,sep,p=item.partition('=');s=s+'号' if s in '123456' and len(s)==1 else s
                if not sep or s not in SEATS or s in roots:raise ValueError('use --agent-root 2=PATH')
                roots[s]=p
            data=league.mixed_game(a.seed,roots,a.python,m,a.mode,a.answer);path=a.replay
        elif a.command=='fork':data=branch.fork(json.loads(Path(a.replay).read_text(encoding='utf-8')),a.ordinal,a.target,m,a.mode);path=a.report
        else:
            if a.seeds<1 or a.seeds>100000:raise ValueError('invalid seeds count')
            ss=list(range(a.seed,a.seed+a.seeds));path=a.report
            if a.command=='bot-compare':data=benchmark.bot_benchmark(ss,m,a.mode)
            else:
                if not 0<a.timeout<=300:raise ValueError('timeout must be 0..300')
                answers=('timely','empty','timeout') if a.answers=='mixed' else (a.answers,)
                progress=lambda x:print(x,file=sys.stderr,flush=True)
                if a.command=='duel':data=league.crossover(a.a_root,a.b_root,ss,a.python,m,answers,a.timeout,True,progress)
                else:data=league.paired(a.a_root,a.b_root,ss,a.python,m,a.mode,a.group,answers,a.timeout,progress)
        data['provenance']=meta;write(path,data)
        print(json.dumps(data.get('summary',{'report':str(path),'kind':data.get('kind',a.command)}),ensure_ascii=False,indent=2))
    except (ValueError,RuntimeError,OSError,KeyError,TypeError) as exc:parser.error(str(exc))

if __name__=='__main__':main()
