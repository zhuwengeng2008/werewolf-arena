"""Version-isolated offline ASGI league with paired crossover and strict errors."""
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
import threading
import tempfile
from arena.game import Referee, SEATS, dealt_roles, faction
from arena.modes import source_digest
from .tactical import TacticalBot, lineup


def fingerprint(root):
    root=Path(root).resolve();src=root/'werewolf'
    if not (src/'app.py').is_file():raise ValueError('Agent root must contain werewolf/app.py')
    files=[p for p in src.rglob('*') if p.is_file() and p.suffix in ('.py','.pkl','.npz') and '__pycache__' not in p.parts]
    if (root/'requirements.txt').is_file():files.append(root/'requirements.txt')
    hashes={}
    for p in sorted(files):
        data=p.read_bytes()
        if data.startswith(b'version https://git-lfs.github.com/spec/v1'):raise ValueError('unmaterialized LFS: '+p.name)
        hashes[p.relative_to(root).as_posix()]=hashlib.sha256(data).hexdigest()
    digest=hashlib.sha256(json.dumps(hashes,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return {'sha256':digest,'files':hashes}

# Explicit research configuration, not inferred production settings.
CONFIG={
 'WEREWOLF_SDK_REQUEST_POLICY':'legacy','WEREWOLF_IFLOW_TRANSPORT_MODE':'off',
 'WEREWOLF_CORE_SHADOW':'off','WEREWOLF_RELATION_SHADOW':'off','WEREWOLF_BAYES_MODE':'off','WEREWOLF_CSP_MODE':'off','WEREWOLF_SHARED_INTEL':'1',
 'VILLAGER_OPENING_DISCIPLINE':'on','VILLAGER_CRISIS_DISCIPLINE':'on','VILLAGER_TERMINAL_VOTE':'off',
 'VILLAGER_REPORT_DUEL':'on','VILLAGER_SPLIT_REPORT':'on','VILLAGER_PUBLIC_COORDINATION':'on',
 'WOLF_TEAM_TACTICS':'off','WOLF_FAKE_SEER_MODE':'off','GOOD_TEAM_COORDINATION':'on','WITCH_STRATEGIC_MEDICINE':'on',
 'SEER_R17_LEADERSHIP':'on','SEER_FIRST_DAY_GOLD_MODE':'brief','SEER_SKILL_SELECTION_MODE':'fast',
}


class Worker:
    def __init__(self,root,python=sys.executable,timeout=60):
        root=Path(root).resolve();self.timeout=timeout;self.failed=False
        self.inbox=queue.Queue();self.stderr=tempfile.TemporaryFile(mode="w+b")
        allowed=('PATH','SYSTEMROOT','WINDIR','TEMP','TMP','TMPDIR','HOME','USERPROFILE','LOCALAPPDATA','APPDATA','LANG','LC_ALL','LD_LIBRARY_PATH','SYSTEMDRIVE','COMSPEC','PATHEXT')
        env={k:os.environ[k] for k in allowed if k in os.environ}
        env.update(CONFIG);env.update({'MODEL_NAME':'offline-lab','API_KEY':'offline-test','BASE_URL':'http://127.0.0.1:1',
          'NO_PROXY':'*','no_proxy':'*','PYTHONUTF8':'1','PYTHONDONTWRITEBYTECODE':'1','PYTHONHASHSEED':'0',
          'OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1','LAB_AGENT_ROOT':str(root),
          'PYTHONPATH':os.pathsep.join((str(Path(__file__).resolve().parents[1]),str(root/'werewolf')))})
        self.proc=subprocess.Popen([str(python),'-u','-m','arena_lab.worker'],cwd=str(root/'werewolf'),env=env,
          stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=self.stderr,text=True,encoding='utf-8',bufsize=1)
        def reader():
            for line in self.proc.stdout:self.inbox.put(line)
            self.inbox.put(None)
        self.reader=threading.Thread(target=reader,daemon=True);self.reader.start()
        try:self.hello=self.receive()
        except BaseException:self.close();raise

    def receive(self):
        try:line=self.inbox.get(timeout=self.timeout)
        except queue.Empty:self.failed=True;raise RuntimeError('offline worker response timeout')
        if line is None:
            self.failed=True;self.stderr.seek(0,2);end=self.stderr.tell();self.stderr.seek(max(0,end-1800));raise RuntimeError('offline worker stopped: '+self.stderr.read().decode('utf-8','replace'))
        try:data=json.loads(line)
        except ValueError:self.failed=True;raise RuntimeError('offline worker protocol error')
        if data.get('ok') is not True:self.failed=True;raise RuntimeError(data.get('error','worker error'))
        return data

    def request(self,cmd):
        if self.failed:raise RuntimeError('uncertain worker state')
        try:
            self.proc.stdin.write(json.dumps(cmd,ensure_ascii=True)+'\n');self.proc.stdin.flush();return self.receive()
        except (OSError,RuntimeError,ValueError):self.failed=True;raise

    def close(self):
        if self.proc.poll() is None:
            if not self.failed:
                try:
                    self.proc.stdin.write('{"op":"close"}\n');self.proc.stdin.flush()
                except (OSError,ValueError):pass
            else:self.proc.kill()
            try:self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:self.proc.kill();self.proc.wait(timeout=3)
        for pipe in (self.proc.stdin,self.proc.stdout):pipe.close()
        self.reader.join(timeout=1);self.stderr.close()

    def __enter__(self):return self
    def __exit__(self,*_):self.close()


class AgentSeat:
    def __init__(self,worker,seed,seat,role,mode,model):
        self.worker=worker;self.seat=seat;self.role=role;self.trace=[];self.uncertain=False
        worker.request(dict(op='init',seed=seed,seat=seat,role=role,mode=mode,model=model or {}))
    def act(self,v):
        if (v.seat,v.role)!=(self.seat,self.role):raise RuntimeError('seat mismatch')
        try:
            d=self.worker.request(dict(op='act',**asdict(v)));self.trace.append(dict(day=v.round,action=v.action,result=d['result'],probes=d['probes'],timeouts=d['timeouts'],elapsed_ms=d['elapsed_ms'],delivered=d['delivered']))
            return d['result']
        except (RuntimeError,OSError,ValueError):self.uncertain=True;raise
    def flush_notices(self,role,notices):
        if self.uncertain:raise RuntimeError('uncertain seat delivery')
        d=self.worker.request(dict(op='finish',role=role,notices=[asdict(n) for n in notices]))
        if d['delivered']!=len(notices):raise RuntimeError('terminal inbox incomplete')


def crossover(a_root,b_root,seeds,python=sys.executable,model=None,modes=('timely','empty'),timeout=30,record=False,progress=None):
    """Both arms for each seed: A as good vs B wolves, then swap. Four
    independent workers per version; no process simultaneously holds two seats.
    """
    if not seeds or len(set(seeds))!=len(seeds) or not modes or any(x not in ('timely','empty','timeout') for x in modes):raise ValueError('bad league plan')
    sources={'A':fingerprint(a_root),'B':fingerprint(b_root)};rows=[]
    with ExitStack() as stack:
        workers={label:[stack.enter_context(Worker(root,python,timeout)) for i in range(4)] for label,root in [('A',a_root),('B',b_root)]}
        runtime={k:[w.hello for w in ws] for k,ws in workers.items()}
        if progress:progress("workers ready")
        for i,seed in enumerate(seeds):
            mode=modes[i%len(modes)];roles=dealt_roles(seed);pair=[]
            for good_version in ('A','B'):
                used=Counter();players={};assignment={}
                for s in SEATS:
                    label=good_version if roles[s]!='wolf' else ('B' if good_version=='A' else 'A');assignment[s]=label
                    worker=workers[label][used[label]];used[label]+=1
                    players[s]=AgentSeat(worker,seed,s,roles[s],mode,model)
                r=Referee(seed,players,record=record).run()
                row=dict(seed=seed,mode=mode,good_version=good_version,winner=r['winner'],a_win=(r['winner']=='good')==(good_version=='A'),roles=roles,assignment=assignment,invalid=r['invalid'],traces={s:p.trace for s,p in players.items()},survivors=r['survivors'],reason=r['reason'])
                if record:row['events']=r['events']
                pair.append(row)
            rows.append(pair)
            if progress:progress(f"paired seed={seed} mode={mode} A wins={sum(r['a_win'] for r in pair)}")
    if fingerprint(a_root)!=sources['A'] or fingerprint(b_root)!=sources['B']:raise RuntimeError('Agent source changed during experiment')
    return {'kind':'actual-source-ASGI-proxy-crossover','arena_v21_digest':source_digest(),'sources':sources,'runtime':runtime,'config':CONFIG,'seeds':list(seeds),'rows':rows,'summary':summarize(rows),'limits':'offline model substitute, not real Qwen; caller labels not remote deployment proof; 4 good vs 2 wolves swapped, uncertainty clustered by seed'}


def summarize(pairs):
    n=len(pairs);a=sum(r['a_win'] for pair in pairs for r in pair);invalid=sum(sum(r['invalid'].values()) for pair in pairs for r in pair)
    diffs=[sum(r['a_win'] for r in pair)-1 for pair in pairs]
    rng=random.Random('lab3-crossover-bootstrap');values=sorted(.5+sum(rng.choice(diffs) for _ in diffs)/(2*n) for _ in range(1000)) if n else []
    modes=defaultdict(lambda:[0,0]);roles=defaultdict(lambda:[0,0])
    for pair in pairs:
        for r in pair:
            modes[r['mode']][0]+=int(r['a_win']);modes[r['mode']][1]+=1
            for s,label in r['assignment'].items():
                if label=='A':roles[r['roles'][s]][0]+=int(r['a_win']);roles[r['roles'][s]][1]+=1
    return dict(pairs=n,games=2*n,a_wins=a,b_wins=2*n-a,a_win_rate=a/(2*n) if n else None,
                seed_cluster_bootstrap_95=[values[25],values[974]] if values else None,invalid_actions=invalid,
                paired_a_both=sum(d==1 for d in diffs),paired_b_both=sum(d==-1 for d in diffs),split=sum(d==0 for d in diffs),
                by_mode=dict(modes),a_by_role=dict(roles),timeouts=sum(len(t['timeouts']) for pair in pairs for r in pair for ts in r['traces'].values() for t in ts),probes=sum(len(t['probes']) for pair in pairs for r in pair for ts in r['traces'].values() for t in ts))


def mixed_game(seed,roots,python=sys.executable,model=None,mode='l4',answer='empty',timeout=30):
    if not set(roots)<=set(SEATS) or mode not in ('l4','stress','l4-v31','stress-v31'):raise ValueError('invalid mixed game')
    roles=dealt_roles(seed);styles=lineup(seed,mode);sources={s:fingerprint(root) for s,root in roots.items()}
    with ExitStack() as stack:
        players={s:AgentSeat(stack.enter_context(Worker(roots[s],python,timeout)),seed,s,roles[s],answer,model) if s in roots else TacticalBot(styles[s],seed,s,model,contextual=mode.endswith('-v31')) for s in SEATS}
        result=Referee(seed,players,record=True).run()
        result['agent_traces']={s:p.trace for s,p in players.items() if s in roots}
    if any(fingerprint(roots[s])!=m for s,m in sources.items()):raise RuntimeError('Agent source changed')
    result['lab']={'mode':mode,'answer':answer,'lineup':{s:'actual-ASGI' if s in roots else styles[s] for s in SEATS},'sources':sources,'config':CONFIG,'arena_v21_digest':source_digest()}
    return result


def paired(a_root,b_root,seeds,python=sys.executable,model=None,mode='l4',group='rotate',answers=('timely','empty'),timeout=30,progress=None):
    """A=candidate, B=baseline; same roles, seats, seed, opponents, answer mode.
    All six seats for rotate; entire good or wolf faction for team trials.
    No failed/invalid matches silently excluded.
    """
    if group not in ('rotate','good-team','wolf-team') or mode not in ('l4','stress','l4-v31','stress-v31'):raise ValueError('invalid pair group')
    if not seeds or len(set(seeds))!=len(seeds) or not answers or any(x not in ('timely','empty','timeout') for x in answers):raise ValueError('bad pair plan')
    sources={'A':fingerprint(a_root),'B':fingerprint(b_root)};rows=[];nworkers={'rotate':1,'good-team':4,'wolf-team':2}[group]
    with ExitStack() as stack:
        workers={label:[stack.enter_context(Worker(root,python,timeout)) for _ in range(nworkers)] for label,root in [('A',a_root),('B',b_root)]}
        runtime={k:[w.hello for w in ws] for k,ws in workers.items()}
        for i,seed in enumerate(seeds):
            roles=dealt_roles(seed);answer=answers[i%len(answers)];styles=lineup(seed,mode)
            groups=[(s,) for s in SEATS] if group=='rotate' else [tuple(s for s in SEATS if faction(roles[s])==('good' if group=='good-team' else 'wolf'))]
            for seats in groups:
                outcomes={};side=faction(roles[seats[0]])
                for label in ('B','A'):
                    remotes={s:AgentSeat(workers[label][j],seed,s,roles[s],answer,model) for j,s in enumerate(seats)}
                    players={s:remotes[s] if s in remotes else TacticalBot(styles[s],seed,s,model,contextual=mode.endswith('-v31')) for s in SEATS}
                    r=Referee(seed,players,record=True).run()
                    outcomes[label]={'win':r['winner']==side,'invalid':r['invalid'],'winner':r['winner'],'traces':{s:p.trace for s,p in remotes.items()},'events':r['events']}
                rows.append({'seed':seed,'seats':seats,'roles':{s:roles[s] for s in seats},'answer':answer,'mode':mode,**outcomes})
            if progress:progress(f'paired seed={seed} group={group}')
    if any(fingerprint(root)!=sources[k] for k,root in [('A',a_root),('B',b_root)]):raise RuntimeError('Agent source changed')
    def metrics(rs):
        return {'pairs':len(rs),'baseline_wins':sum(r['B']['win'] for r in rs),'candidate_wins':sum(r['A']['win'] for r in rs),
                'old_win_to_loss':sum(r['B']['win'] and not r['A']['win'] for r in rs),'old_loss_to_win':sum(r['A']['win'] and not r['B']['win'] for r in rs),
                'invalid_baseline':sum(sum(r['B']['invalid'].values()) for r in rs),'invalid_candidate':sum(sum(r['A']['invalid'].values()) for r in rs),
                'changed_action_pairs':sum({s:[(t['day'],t['action'],t['result']) for t in ts] for s,ts in r['A']['traces'].items()}!={s:[(t['day'],t['action'],t['result']) for t in ts] for s,ts in r['B']['traces'].items()} for r in rs)}
    by=defaultdict(list)
    for r in rows:by[('+'.join(sorted(r['roles'].values())),r['answer'])].append(r)
    return {'kind':'same-seat-actual-ASGI-proxy-paired','group':group,'mode':mode,'sources':sources,'runtime':runtime,'config':CONFIG,'arena_v21_digest':source_digest(),'rows':rows,'summary':metrics(rows),'strata':{':'.join(k):metrics(v) for k,v in by.items()},'limits':'proxy model, not real LLM; no excluded games, aggregate outcomes alone are not promotion gates'}
