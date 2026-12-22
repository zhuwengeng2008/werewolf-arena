"""Frozen plan, local offline evaluation. Use from V3.2 root with PYTHONHASHSEED=0."""
import argparse, hashlib,json,os,sys,time
from pathlib import Path
from collections import Counter
from contextlib import ExitStack
from arena.game import SEATS,Referee
from arena.modes import lineup as old_lineup, make_bot
from arena_lab.tactical import TacticalBot,lineup
from arena_lab.__main__ import model,lab_digest
from arena_hetero.__main__ import Pool,crossover,paired,mix_assignment,stable,fork,profile_metrics,lab_hash
from arena_hetero.dataset import export
from arena_hetero.external_sources import file_sha
ROOT=Path(__file__).resolve().parents[2]
PLAN=json.loads((ROOT/'evidence/v32/plan.json').read_text(encoding='utf-8'))
FREEZE=json.loads((ROOT/'evidence/v32/freeze.json').read_text(encoding='utf-8'))
def check():
    if os.environ.get('PYTHONHASHSEED')!='0':raise RuntimeError('PYTHONHASHSEED=0 required')
    if lab_hash()!=FREEZE['lab_sha256'] or any(file_sha(ROOT/p)!=h for p,h in FREEZE['files'].items()):raise RuntimeError('freeze mismatch')
def save(path,d):
    check()
    with Path(path).open('x',encoding='utf-8') as f:json.dump(d,f,ensure_ascii=False,separators=(',',':'));f.write('\n')
def seq(p):return list(range(p['start'],p['start']+p['count']))
def oldhash(r):return hashlib.sha256(json.dumps(r,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def main():
    p=argparse.ArgumentParser();p.add_argument('--archive',required=True);p.add_argument('--agent-root',required=True);p.add_argument('--outdir',required=True);p.add_argument('task');a=p.parse_args();out=Path(a.outdir);out.mkdir(parents=True,exist_ok=True);check();start=time.monotonic()
    if a.task=='legacy':
        for mode in PLAN['legacy']['modes']:
            rows=[]
            for seed in seq(PLAN['legacy']):
                r=Referee(seed,{s:make_bot(seed,s,st) for s,st in old_lineup(seed,mode).items()},True).run();rows.append(dict(seed=seed,sha256=oldhash(r),winner=r['winner'],invalid=sum(r['invalid'].values())))
            prior=json.loads((ROOT/'evidence/runs'/('legacy-'+mode+'.json')).read_text(encoding='utf-8'))['rows'];assert rows==prior,mode
            save(out/('legacy-'+mode+'.json'),dict(mode=mode,rows=rows,summary={'pairs':len(rows),'equal':len(rows)},freeze=FREEZE['lab_sha256']))
        for mode,q in PLAN['legacy_dynamic'].items():
            rows=[];m=model(str(ROOT/'config/field_model.json'))
            for seed in seq(q):
                r=Referee(seed,{s:TacticalBot(st,seed,s,m,contextual=False) for s,st in lineup(seed,mode).items()},True).run();h=oldhash(r);assert not r['invalid'];rows.append(dict(seed=seed,base_hash=h,new_hash=h,winner=r['winner']))
            prior=json.loads((ROOT/'evidence/runs'/('compat_'+mode+'.json')).read_text(encoding='utf-8'))['rows'];assert rows==prior,mode
            save(out/('compat-'+mode+'.json'),dict(mode=mode,rows=rows,summary={'pairs':len(rows),'equal':len(rows)},freeze=FREEZE['lab_sha256']))
        print('3200 legacy replay hash checks pass');return
    with ExitStack() as st:
        pool=Pool(st,a.archive,{'r181':a.agent_root},sys.executable,30)
        progress=lambda seed:print(a.task,seed,flush=True)
        duel=next((q for q in PLAN['duels'] if q['name']==a.task),None)
        if duel:d=crossover(pool,duel['a'],duel['b'],seq(duel),progress)
        elif a.task=='mix':
            q=PLAN['mix'];rows=[]
            for seed in seq(q):rows.append(pool.play(seed,mix_assignment(seed,q['labels'])));progress(seed)
            d=dict(kind='heterogeneous-mix',rows=rows,seeds=seq(q),profile_metrics=profile_metrics(rows),summary=dict(games=len(rows),invalid=sum(sum(r['invalid'].values()) for r in rows),good_wins=sum(r['winner']=='good' for r in rows)))
        elif a.task=='self_pair':
            q=PLAN['self_pair'];d=paired(pool,'r181','r181',q['labels'],seq(q),'rotate',progress)
            assert all(stable(r['A'])==stable(r['B']) for r in d['rows'])
        elif a.task.startswith('team_'):
            q=PLAN['team_pair'];d=paired(pool,'r181','r181',q['labels'],seq(q),a.task.split('_')[1],progress)
            assert all(stable(r['A'])==stable(r['B']) for r in d['rows'])
        elif a.task=='branch':
            q=PLAN['branch'];rows=[];no_vote=[]
            for seed in seq(q):
                r=pool.play(seed,mix_assignment(seed,q['labels']));assert not r['invalid'];acts=[e for e in r['events'] if e['event']=='action'];idx=next((i for i,e in enumerate(acts) if e['phase']=='vote'),None)
                if idx is None:no_vote.append(r);progress(seed);continue
                e=acts[idx];target=next(s for s in e['choices'] if s!=e['result']);rows.append(fork(pool,r,idx,target));progress(seed)
            d=dict(kind='heterogeneous-branch-suite',rows=rows,no_vote=no_vote,summary=dict(planned=q['count'],branched=len(rows),no_vote=len(no_vote),changed_winner=sum(r['original']['winner']!=r['candidate']['winner'] for r in rows)))
        else:raise ValueError('unknown task')
        d['metadata']=pool.metadata()
    d['elapsed_s']=round(time.monotonic()-start,3);save(out/(a.task+'.json'),d);print(d['summary'],flush=True)
    if a.task=='mix':print('dataset',export(out/'mix.json',out/'dataset')['counts'],flush=True)
if __name__=='__main__':main()
