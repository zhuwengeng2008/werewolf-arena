"""Heterogeneous, zero-API league over the frozen V2.1 referee.
The external profiles are exact reviewed local policy paths, not live LLMs.
"""
import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import queue
import random
import subprocess
import sys
import tempfile
import threading
from arena.game import Referee, SEATS, dealt_roles, faction, Notice, Observation
from arena.modes import source_digest
from .external_sources import PROFILES, prepare, verify, file_sha
from arena_lab.league import Worker, summarize, CONFIG
from arena_lab.tactical import TacticalBot, lineup
from arena_lab.benchmark import behavior, arm_votes

VERSION='arena-lab-v3.2'
BOTS=('l4-v31','stress-v31','l4','stress')
LAB=Path(__file__).resolve().parents[1]

def canonical(o):return json.dumps(o,ensure_ascii=True,sort_keys=True,separators=(',',':')).encode()
def digest(o):return hashlib.sha256(canonical(o)).hexdigest()
def lab_hash():
    return digest({p.relative_to(LAB).as_posix():file_sha(p) for d in ('arena','arena_lab','arena_hetero','config') for p in sorted((LAB/d).rglob('*')) if p.is_file() and p.suffix in ('.py','.json')})

def trusted_fingerprint(root):
    root=Path(root).resolve();src=root/'werewolf'
    if not (src/'app.py').is_file():raise ValueError('trusted Agent root must contain werewolf/app.py')
    files=[p for p in src.rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix in ('.py','.json','.npz','.pkl','.txt','.png','.jpg','.jpeg')]
    if (root/'requirements.txt').is_file():files.append(root/'requirements.txt')
    if any(p.is_symlink() for p in files):raise ValueError('symlink in trusted source')
    return {p.relative_to(root).as_posix():file_sha(p) for p in sorted(files)}

def reference_hashes(root,files):
    root=Path(root)
    return {p:hashlib.sha256((root/p).read_bytes().replace(b'\r\n',b'\n') if Path(p).suffix in ('.py','.json','.txt') else (root/p).read_bytes()).hexdigest() for p in files}


class ExternalWorker(Worker):
    def __init__(self,root,profile,python,timeout=30):
        self.timeout=timeout;self.failed=False;self.inbox=queue.Queue();self.stderr=tempfile.TemporaryFile(mode='w+b')
        self.home=tempfile.TemporaryDirectory(prefix='arena-seat-')
        allowed=('PATH','SYSTEMROOT','WINDIR','LANG','LC_ALL','LD_LIBRARY_PATH','SYSTEMDRIVE','COMSPEC','PATHEXT')
        env={k:os.environ[k] for k in allowed if k in os.environ}
        env.update({k:self.home.name for k in ('HOME','USERPROFILE','APPDATA','LOCALAPPDATA','TEMP','TMP','TMPDIR')})
        env.update(PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1',PYTHONHASHSEED='0',OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',PYTHONPATH=str(LAB),LAB_EXTERNAL_ROOT=str(root),LAB_EXTERNAL_PROFILE=profile)
        try:
            self.proc=subprocess.Popen([str(python),'-u','-m','arena_hetero.external_worker'],cwd=self.home.name,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=self.stderr,text=True,encoding='utf-8',bufsize=1)
        except BaseException:self.home.cleanup();self.stderr.close();raise
        def reader():
            for line in self.proc.stdout:self.inbox.put(line)
            self.inbox.put(None)
        self.reader=threading.Thread(target=reader,daemon=True);self.reader.start()
        try:
            self.hello=self.receive()
            if self.hello['source_sha256']!=verify(root,profile) or self.hello['profile']!=profile or self.hello['blocks'] or self.hello['source_errors']:raise RuntimeError('worker identity or audit failure')
        except BaseException:self.close();raise
    def close(self):
        try:super().close()
        finally:self.home.cleanup()

class Seat:
    def __init__(self,worker,seed,seat,role,external,model):
        self.worker=worker;self.seat=seat;self.role=role;self.external=external;self.trace=[];self.finish=None;self.failed=False
        worker.request(dict(op='init',seed=seed,seat=seat,role=role,mode='empty',model=model))
    def act(self,v):
        if (v.seat,v.role)!=(self.seat,self.role):raise RuntimeError('seat mismatch')
        cmd=dict(op='act',**asdict(v))
        try:
            r=self.worker.request(cmd)
            if r['delivered']!=len(v.notices) or r.get('blocks') or r.get('source_errors'):raise RuntimeError('delivery/security failure')
            self.trace.append(dict(day=v.round,action=v.action,input_sha256=digest(asdict(v)),delivered=r['delivered'],raw=r.get('raw',r['result']),result=r['result'],probes=r['probes'],timeouts=r['timeouts'],elapsed_ms=r['elapsed_ms'],decision_calls=r.get('decision_calls',0)))
            return r['result']
        except (RuntimeError,ValueError,OSError):self.failed=True;raise
    def flush_notices(self,role,notices):
        if self.failed:raise RuntimeError('uncertain worker state')
        d=self.worker.request(dict(op='finish',role=role,notices=[asdict(n) for n in notices]))
        if d['delivered']!=len(notices) or d.get('blocks') or d.get('source_errors'):raise RuntimeError('terminal delivery/security failure')
        self.finish=dict(delivered=d['delivered'],input_sha256=digest([asdict(n) for n in notices]))

class LocalBot:
    def __init__(self,bot):self.bot=bot;self.trace=[];self.finish=None
    def act(self,v):
        result=self.bot.act(v);self.trace.append(dict(day=v.round,action=v.action,input_sha256=digest(asdict(v)),delivered=len(v.notices),raw=result,result=result,probes=[],timeouts=[],elapsed_ms=0,decision_calls=0));return result
    def flush_notices(self,role,notices):self.finish=dict(delivered=len(notices),input_sha256=digest([asdict(n) for n in notices]))

class Pool:
    def __init__(self,stack,archive,roots,python,timeout):
        self.stack=stack;self.python=python;self.timeout=timeout;self.workers=defaultdict(list);self.roots={k:Path(v).resolve() for k,v in roots.items()};self.trusted={k:trusted_fingerprint(v) for k,v in self.roots.items()};self.start_hash=lab_hash()
        if 'r181' in self.roots:
            ref=json.loads((LAB/'config/r181_reference.json').read_text(encoding='utf-8'))
            if reference_hashes(self.roots['r181'],self.trusted['r181'])!=ref['runtime_files']:raise ValueError('R18.1 source does not match frozen reference; use snapshot or explicit candidate label')
        self.model=json.loads((LAB/'config/field_model.json').read_text(encoding='utf-8'))
        tmp=Path(stack.enter_context(tempfile.TemporaryDirectory(prefix='arena-sources-')));self.source=tmp/'reviewed';self.manifest=prepare(archive,self.source)
        self.profiles={k:verify(self.source/k.split('-')[0],k) for k in PROFILES}
    def make(self,label,slot,seed,seat,role):
        if label in BOTS:
            styles=lineup(seed,label)
            return LocalBot(TacticalBot(styles[seat],seed,seat,self.model,contextual=label.endswith('-v31')))
        if label not in PROFILES and label not in self.roots:raise ValueError('unknown profile '+label)
        ws=self.workers[label]
        while len(ws)<=slot:
            w=ExternalWorker(self.source/label.split('-')[0],label,self.python,self.timeout) if label in PROFILES else Worker(self.roots[label],self.python,self.timeout)
            ws.append(self.stack.enter_context(w))
        return Seat(ws[slot],seed,seat,role,label in PROFILES,self.model)
    def play(self,seed,assignment,override=None):
        roles=dealt_roles(seed);used=Counter();players={}
        for s in SEATS:
            label=assignment[s];players[s]=self.make(label,used[label],seed,s,roles[s]);used[label]+=1
        ref=BranchReferee(seed,players,override) if override else Referee(seed,players,record=True)
        r=ref.run();r['assignment']=dict(assignment);r['traces']={s:p.trace for s,p in players.items()};r['finish']={s:p.finish for s,p in players.items()}
        audit_game(r,override)
        return r
    def metadata(self):
        if lab_hash()!=self.start_hash:raise RuntimeError('lab source changed')
        if any(trusted_fingerprint(v)!=self.trusted[k] for k,v in self.roots.items()):raise RuntimeError('trusted source changed')
        if any(verify(self.source/k.split('-')[0],k)!=v for k,v in self.profiles.items()):raise RuntimeError('external source changed')
        return dict(version=VERSION,legacy_digest=source_digest(),lab_sha256=self.start_hash,archive_sha256=self.manifest['archive_sha256'],external_sources=self.profiles,trusted_sources=self.trusted,runtime={k:[w.hello for w in ws] for k,ws in self.workers.items()},python=sys.version.split()[0],hashseed=os.environ.get('PYTHONHASHSEED'),trusted_config=CONFIG,model_mode='empty',limits='local decisions; no image recognition, remote evidence model or live LLM; trusted source process isolation not a hostile-code sandbox')


def audit_game(r,override=None,collect=None):
    """Independent notification and view digest reconstruction, no ground truth sent to seats."""
    roles=r['roles'];alive=set(SEATS);inboxes={s:[] for s in SEATS};indexes=Counter();votes=[];seen_ballots=[];day=None;actions=0
    for e in r['events']:
        if e['round']!=day:day=e['round'];votes=[];seen_ballots=[]
        if e['event']=='notice':
            n=Notice(e['status'],day,e.get('name'),e.get('message'));rec=set(e['recipients']);status=n.status
            if status=='start':
                if rec!={n.name}:raise RuntimeError('start recipient mismatch')
                if roles[n.name]=='wolf':
                    mate=next(s for s in SEATS if s!=n.name and roles[s]=='wolf')
                    if n.message!='你的队友是'+mate:raise RuntimeError('wrong team')
                elif n.message is not None:raise RuntimeError('unexpected start secret')
            elif status=='wolf_speech':
                if rec!={s for s in alive if roles[s]=='wolf' and s!=n.name} or roles[n.name]!='wolf':raise RuntimeError('wolf channel mismatch')
            elif status=='skill_result':
                if n.message is None:expected={s for s in alive if roles[s]=='wolf'}
                elif n.message.startswith('女巫'):expected={s for s in alive if roles[s]=='witch'}
                else:
                    expected={s for s in alive if roles[s]=='seer'}
                    if n.message!=n.name+'是'+('狼人' if roles[n.name]=='wolf' else '好人'):raise RuntimeError('wrong check')
                if rec!=expected:raise RuntimeError('private receipt mismatch')
            else:
                if rec!=set(SEATS):raise RuntimeError('public delivery mismatch')
            if status in ('night_info','vote_result') and '出局' in (n.message or ''):
                import re
                alive.difference_update(re.findall('[1-6]号',n.message))
            if status=='vote':
                if set(votes)!=alive:raise RuntimeError('ballot disclosed before collection')
                seen_ballots.append(n.name)
            for s in rec:inboxes[s].append(n)
        else:
            s=e['seat'];idx=indexes[s];indexes[s]+=1;t=r['traces'][s][idx];phase=e['phase'];actions+=1
            if t['day']!=day or t['action']!=phase or t['delivered']!=len(inboxes[s]):raise RuntimeError('trace sequence mismatch')
            # Exact input hashes: recreate message from referee contract, including witch legal choices.
            choices=tuple(e['choices']);message=None
            if phase=='vote':
                if seen_ballots:raise RuntimeError('current ballot leak');
                votes.append(s);message=','.join(choices)
            elif phase=='skill':
                if roles[s]=='witch':
                    saved=any(x.startswith('救') for x in choices);poison=any(x.startswith('毒') for x in choices)
                    victim=next((x[1:] for x in choices if x.startswith('救')),None)
                    message=(f'今晚{victim}被杀' if victim else '未提供刀口')+f'，解药{"可用" if saved else "不可用"}，毒药{"可用" if poison else "不可用"}。'
                    # No knife (invalid wolf skill) with antidote still available: derive actual potion state from prior receipts.
                    if not victim:
                        saved=not any(n.status=='skill_result' and (n.message or '').startswith('女巫救了') for n in inboxes[s])
                        message='未提供刀口'+f'，解药{"可用" if saved else "不可用"}，毒药{"可用" if poison else "不可用"}。'
                else:message=','.join(choices)
            elif phase=='discuss' and not choices:message='你已经出局，请发表最后的遗言'
            view=asdict(Observation(s,roles[s],phase,day,message,choices,tuple(inboxes[s])))
            expected=digest(view)
            if expected!=t['input_sha256']:raise RuntimeError('view hash mismatch')
            if collect is not None:collect.append((view,e,t))
            if override and actions-1==override[0]:
                if e['result']!=override[1]:raise RuntimeError('branch action mismatch')
            else:
                raw=t['result'];raw=raw.strip() if isinstance(raw,str) else None
                effective=raw[:240] if phase in ('discuss','wolf_speech') and raw else raw if raw in choices else None
                if e['result']!=effective:raise RuntimeError('action/result mismatch')
    for s in SEATS:
        if indexes[s]!=len(r['traces'][s]) or r['finish'][s]!=dict(delivered=len(inboxes[s]),input_sha256=digest([asdict(n) for n in inboxes[s]])):raise RuntimeError('terminal trace mismatch')
    return actions

class BranchReferee(Referee):
    """All original decisions replayed with fresh state, then one vote overridden.
    Do not skip prefix calls: stateful policies must see their own actions.
    """
    def __init__(self,seed,players,override):
        super().__init__(seed,players,record=True);self.ordinal,self.target=override;self.n=0;self.applied=False
    def _ask(self,seat,action,choices=(),message=None,audience=None):
        idx=self.n;self.n+=1
        if idx!=self.ordinal:return super()._ask(seat,action,choices,message,audience)
        if action!='vote' or self.target not in choices:raise ValueError('illegal fork')
        p=self.players[seat];target=self.target
        class Override:
            def act(self,v):p.act(v);return target
        self.players[seat]=Override()
        try:r=super()._ask(seat,action,choices,message,audience)
        finally:self.players[seat]=p
        self.applied=True;return r
    def run(self):
        r=super().run()
        if not self.applied:raise ValueError('fork not reached')
        return r


def stable(r):
    return {k:v for k,v in r.items() if k!='traces'}|{'traces':{s:[{k:v for k,v in t.items() if k!='elapsed_ms'} for t in ts] for s,ts in r['traces'].items()}}

def fork(pool,replay,ordinal,target):
    actions=[e for e in replay['events'] if e['event']=='action']
    if replay['invalid'] or type(ordinal)!=int or not 0<=ordinal<len(actions) or actions[ordinal]['phase']!='vote' or target not in actions[ordinal]['choices']:raise ValueError('need legal local replay and vote')
    original=pool.play(replay['seed'],replay['assignment'])
    if stable(original)!=stable(replay):raise RuntimeError('original not reproducible')
    branch=pool.play(replay['seed'],replay['assignment'],(ordinal,target))
    cut=next(i for i,e in enumerate(replay['events']) if e is actions[ordinal])
    if branch['events'][:cut]!=replay['events'][:cut]:raise RuntimeError('prefix diverged')
    if branch['invalid']:raise RuntimeError('branch illegal action')
    before=Counter(e['seat'] for e in replay['events'][:cut] if e['event']=='action')
    before[actions[ordinal]['seat']]+=1
    for s,n in before.items():
        a=[{k:v for k,v in t.items() if k!='elapsed_ms'} for t in replay['traces'][s][:n]]
        b=[{k:v for k,v in t.items() if k!='elapsed_ms'} for t in branch['traces'][s][:n]]
        if a!=b:raise RuntimeError('branch prefix policy trace mismatch')
    # Branch policy's internal chosen action remains original, while referee executes override.
    # This estimates intervention with policy memory intact; not counterfactual self-belief repair.
    return dict(seed=replay['seed'],ordinal=ordinal,original=original,candidate=branch,original_vote=actions[ordinal]['result'],alternate=target,limits='stateful original prefix rerun; only executed vote forced; own internal intended vote may differ')


def profile_metrics(games):
    stats=defaultdict(Counter)
    for r in games:
        for s,label in r['assignment'].items():
            role=r['roles'][s];c=stats[label];win=r['winner']==faction(role)
            c['seats']+=1;c['wins']+=int(win);c['seats:'+role]+=1;c['wins:'+role]+=int(win)
            c['invalid']+=r['invalid'].get(s,0);c['actions']+=len(r['traces'][s]);c['model_substitutes']+=sum(len(t['probes']) for t in r['traces'][s]);c['protocol_normalizations']+=sum(t['raw']!=t['result'] for t in r['traces'][s]);c['math_decisions']+=sum(t.get('decision_calls',0) for t in r['traces'][s])
        for label,c in arm_votes(r,r['assignment']).items():stats[label].update(c)
    return {k:dict(v) for k,v in sorted(stats.items())}

def crossover(pool,a,b,seeds,progress=None):
    rows=[]
    for seed in seeds:
        roles=dealt_roles(seed);pair=[]
        for good in (a,b):
            bad=b if good==a else a;assignment={s:bad if roles[s]=='wolf' else good for s in SEATS};r=pool.play(seed,assignment)
            r.update(mode='empty',good_version='A' if good==a else 'B',a_win=(r['winner']=='good')==(good==a))
            pair.append(r)
        rows.append(pair)
        if progress:progress(seed)
    # Shared summarizer expects A/B labels. Do not mutate original rows.
    projected=[[dict(r,assignment={s:'A' if x==a else 'B' for s,x in r['assignment'].items()}) for r in pair] for pair in rows]
    by=defaultdict(Counter)
    for pair in rows:
        for r in pair:
            for label,c in arm_votes(r,r['assignment']).items():by[label].update(c)
    return dict(kind='heterogeneous-crossover',a=a,b=b,seeds=list(seeds),rows=rows,summary=summarize(projected),a_good_wins=sum(p[0]['a_win'] for p in rows),a_wolf_wins=sum(p[1]['a_win'] for p in rows),profile_metrics=profile_metrics([r for p in rows for r in p]),arm_votes={k:dict(v) for k,v in by.items()})


def mix_assignment(seed,labels):
    if not labels or len(labels)>6:raise ValueError('need 1..6 labels')
    labels=[labels[i%len(labels)] for i in range(6)];random.Random(f'v32-lineup:{seed}').shuffle(labels)
    return dict(zip(SEATS,labels))


def paired(pool,a,b,labels,seeds,group='rotate',progress=None):
    rows=[]
    for seed in seeds:
        base=mix_assignment(seed,labels);roles=dealt_roles(seed)
        groups=[(s,) for s in SEATS] if group=='rotate' else [tuple(s for s in SEATS if faction(roles[s])==group)]
        for seats in groups:
            outcomes={}
            for key,label in [('B',b),('A',a)]:
                assignment=dict(base);assignment.update({s:label for s in seats});r=pool.play(seed,assignment);r['win']=r['winner']==faction(roles[seats[0]]);outcomes[key]=r
            rows.append(dict(seed=seed,seats=list(seats),roles={s:roles[s] for s in seats},**outcomes))
        if progress:progress(seed)
    def stats(rs):
        return dict(pairs=len(rs),baseline_wins=sum(r['B']['win'] for r in rs),candidate_wins=sum(r['A']['win'] for r in rs),old_win_to_loss=sum(r['B']['win'] and not r['A']['win'] for r in rs),old_loss_to_win=sum(r['A']['win'] and not r['B']['win'] for r in rs),invalid_baseline=sum(sum(r['B']['invalid'].values()) for r in rs),invalid_candidate=sum(sum(r['A']['invalid'].values()) for r in rs))
    by=defaultdict(list)
    for r in rows:by['+'.join(sorted(r['roles'].values()))].append(r)
    return dict(kind='heterogeneous-paired',a=a,b=b,opponents=labels,group=group,seeds=list(seeds),rows=rows,summary=stats(rows),strata={k:stats(v) for k,v in by.items()})


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--archive',required=True);p.add_argument('--agent-root');p.add_argument('--candidate-root');p.add_argument('--python',default=sys.executable);p.add_argument('--timeout',type=float,default=30);p.add_argument('--out',required=True);p.add_argument('--seed',type=int,default=1120000);p.add_argument('--count',type=int,default=12);p.add_argument('--a',default='003-v25');p.add_argument('--b',default='r181');p.add_argument('--opponents',default='001,003,003-v25,004,l4-v31,stress-v31');p.add_argument('--group',choices=['rotate','good','wolf'],default='rotate');p.add_argument('--replay');p.add_argument('--game-index',type=int,default=0);p.add_argument('--ordinal',type=int);p.add_argument('--target');p.add_argument('command',choices=['duel','mix','paired','fork','smoke']);args=p.parse_args()
    if os.environ.get('PYTHONHASHSEED')!='0':p.error('set PYTHONHASHSEED=0 before launch')
    if not 1<=args.count<=100000 or not 0<args.timeout<=300:p.error('bad count or timeout')
    roots={k:v for k,v in [('r181',args.agent_root),('candidate',args.candidate_root)] if v};seeds=list(range(args.seed,args.seed+args.count));labels=args.opponents.split(',')
    if Path(args.out).exists():p.error('output already exists')
    available=set(PROFILES)|set(BOTS)|set(roots)
    if not 1<=len(labels)<=6 or any(x not in available for x in labels):p.error('unknown opponent or invalid lineup')
    if args.command in ('duel','paired') and (args.a not in available or args.b not in available):p.error('unknown A/B profile')
    with ExitStack() as stack:
        pool=Pool(stack,args.archive,roots,args.python,args.timeout);progress=lambda s:print('completed seed',s,file=sys.stderr,flush=True)
        if args.command=='duel':
            if args.a==args.b:p.error('duel requires two distinct labels')
            data=crossover(pool,args.a,args.b,seeds,progress)
        elif args.command=='paired':data=paired(pool,args.a,args.b,labels,seeds,args.group,progress)
        elif args.command=='fork':
            report=json.loads(Path(args.replay).read_text(encoding='utf-8'));meta=report['metadata'];current=pool.metadata()
            for k in ('lab_sha256','archive_sha256','external_sources','trusted_sources','trusted_config','python','hashseed','model_mode'):
                if meta[k]!=current[k]:raise ValueError('fork provenance mismatch: '+k)
            if report['kind']!='heterogeneous-mix' or not 0<=args.game_index<len(report['rows']):raise ValueError('fork requires mix report and valid game index')
            data=fork(pool,report['rows'][args.game_index],args.ordinal,args.target)
        else:
            rows=[]
            for seed in seeds:
                r=pool.play(seed,mix_assignment(seed,labels));rows.append(r);progress(seed)
            data=dict(kind='heterogeneous-mix',rows=rows,seeds=seeds,profile_metrics=profile_metrics(rows),summary={'games':len(rows),'invalid':sum(sum(r['invalid'].values()) for r in rows),'good_wins':sum(r['winner']=='good' for r in rows)})
        data['metadata']=pool.metadata()
    out=Path(args.out);out.parent.mkdir(parents=True,exist_ok=True)
    # Never overwrite a previous experiment.
    with out.open('x',encoding='utf-8') as f:json.dump(data,f,ensure_ascii=False,separators=(',',':'));f.write('\n')
    print(json.dumps(data.get('summary',{'kind':args.command}),ensure_ascii=False))
if __name__=='__main__':main()
