"""Predeclared paired, coverage-aware strategic benchmark.

Only the evaluator sees roles/outcomes. Every opponent receives the frozen
V3.2 seat-local Observation. External code is still whitelisted by V3.2.
"""
import hashlib,json,os,random,sys
from collections import Counter,defaultdict
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path
from arena.game import SEATS,Referee,dealt_roles,faction,plurality
from arena_lab.league import Worker
from arena_lab.tactical import TacticalBot,Evidence,lineup
from arena_hetero.__main__ import Pool,Seat,LocalBot,audit_game,digest,stable
from .field import signals,ballot_metrics,dump,sha
from . import pressure,ROOT,VERSION

PRESSURE={
    'dual-claim':pressure.CompactPressure,
    'wolf-recant':pressure.RoleConflictPressure,
    'seer-recant':pressure.SurvivingTrueSourcePressure,
    'good-recant':pressure.GoodBluffConflictPressure,
    'sole-seer':pressure.SoleTrueSourcePressure,
    'sole-wolf':pressure.SilentRivalPressure,
    'sole-mate':pressure.SilentRivalMatePressure,
    'sole-good':pressure.SoleGoodSourcePressure,
    'late-report':pressure.LateReportPressure,
    'late-fake':pressure.LateFakeReportPressure,
}
SOCIAL=('coalition-follow','coalition-skeptic','coalition-independent','coalition-swing')
SCENARIOS=('natural-mixed','dual-claim','wolf-recant','seer-recant','good-recant','sole-seer','sole-wolf','sole-mate','sole-good','late-report','late-fake','coalition','three-alive')
ANSWERS=('empty','timely','timeout')
EXTERNAL=('001','003','003-v25','004')
def file_fingerprint():
    return digest({p.relative_to(ROOT).as_posix():sha(p) for p in sorted((ROOT/'arena_strategy').glob('*.py') )})

class CoalitionBot(TacticalBot):
    """Varied response to already-public plans. Not a calibrated LLM model.

    Never read role tables, incoming hidden votes or the candidate arm.
    Seer verified checks and wolf mate knowledge use lawful own view.
    """
    def __init__(self,style,seed,seat,model,behavior,*,contextual=True):
        super().__init__(style,seed,seat,model,contextual=contextual);self.behavior=behavior
    def act(self,v):
        normal=super().act(v)
        if v.action not in ('discuss','vote') or not v.choices:return normal
        e=Evidence(v,contextual=True)
        opts=[t for t in v.choices if t in SEATS and t!=v.seat and t!=e.mate and e.checks.get(t)!='good']
        if not opts:return normal
        verified=[t for t in opts if e.checks.get(t)=='wolf']
        counts=Counter(t for s,t in e.current.items() if s!=v.seat and s in e.alive and t in opts)
        if verified:
            target=self.pick(v,counts,verified,'coalition-verified')
        elif self.behavior=='coalition-independent' or not counts:
            return normal
        elif self.behavior=='coalition-skeptic':
            # Prefer independent decision unless more than one other speaker
            # names the same legal target; do not treat one quote as consensus.
            if max(counts.values())<2:return normal
            target=self.pick(v,counts,opts,'coalition-skeptic')
        elif self.behavior=='coalition-swing':
            if self.draw(v,'coalition-swing')<.45:return normal
            target=self.pick(v,counts,opts,'coalition-swing-target')
        else:
            target=self.pick(v,counts,opts,'coalition-follow')
        if v.action=='vote':return target
        # Keep identity/check claims intact; change only explicit own plan.
        import re
        if isinstance(normal,str) and re.search(r'我今天投[1-6]号',normal):
            return re.sub(r'我今天投[1-6]号',f'我今天投{target}',normal)
        return (normal or '结合已公开的发言判断。')[:185]+f'我今天投{target}。'

class EndgamePressure(CoalitionBot):
    """Legal coverage pressure: wolf may publicly bus its teammate on day 1.
    No outcome, deck or focus-seat inspection. Unusual coverage-only style."""
    def act(self,v):
        normal=super().act(v)
        e=Evidence(v,contextual=True)
        if v.action=='skill' and v.role=='witch' and v.round<=2:
            return '不使用'  # deliberate potion-hold pressure
        if v.role=='wolf' and v.round==1 and v.action in ('discuss','vote') and e.mate in v.choices and v.seat>e.mate:
            if v.action=='vote':return e.mate
            return f'我怀疑{e.mate}，公开发言有矛盾。我今天投{e.mate}。请大家核对。'
        if v.round==1 and v.role!='wolf' and v.action in ('discuss','vote') and v.choices:
            opts=[t for t in v.choices if t!=v.seat and e.checks.get(t)!='good']
            verified=[t for t in opts if e.checks.get(t)=='wolf']
            counts=Counter(t for s,t in e.current.items() if s in e.alive and s!=v.seat and t in opts)
            if verified or counts:
                target=self.pick(v,counts,verified or opts,'endgame-public-focus')
                if v.action=='vote':return target
                import re
                if isinstance(normal,str) and re.search(r'我今天投[1-6]号',normal):
                    return re.sub(r'我今天投[1-6]号',f'我今天投{target}',normal)
                return (normal or '先核对公开信息。')[:185]+f'我今天投{target}。'
        return normal

class StrategySeat(Seat):
    def __init__(self,worker,seed,seat,role,model,answer):
        self.worker=worker;self.seat=seat;self.role=role;self.external=False;self.trace=[];self.finish=None;self.failed=False
        worker.request(dict(op='init',seed=seed,seat=seat,role=role,mode=answer,model=model))

class StrategyPool(Pool):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs);self.answer='empty'
    def make(self,label,slot,seed,seat,role):
        if label in PRESSURE or label in SOCIAL or label=='three-alive':
            style=lineup(seed,'stress-v31')[seat]
            if label in PRESSURE:bot=PRESSURE[label](style,seed,seat,self.model,contextual=True)
            elif label=='three-alive':bot=EndgamePressure(style,seed,seat,self.model,'coalition-skeptic',contextual=True)
            else:bot=CoalitionBot(style,seed,seat,self.model,label,contextual=True)
            return LocalBot(bot)
        if label in self.roots:
            ws=self.workers[label]
            while len(ws)<=slot:ws.append(self.stack.enter_context(Worker(self.roots[label],self.python,self.timeout)))
            return StrategySeat(ws[slot],seed,seat,role,self.model,self.answer)
        return super().make(label,slot,seed,seat,role)

def make_plan(seed,count,scenarios=SCENARIOS,answers=ANSWERS,*,crossover=0,group='villager',bayes='on',model_sha256=None):
    if type(seed)!=int or not 1<=count<=10000 or len(set(scenarios))!=len(scenarios) or not scenarios or any(x not in SCENARIOS for x in scenarios):raise ValueError('invalid plan')
    if not answers or len(set(answers))!=len(answers) or any(x not in ANSWERS for x in answers):raise ValueError('invalid answers')
    if bayes not in ('on','off'):raise ValueError('invalid Bayes mode')
    if not 0<=crossover<=10000 or group not in ('villager','dual','rotate'):raise ValueError('invalid group')
    rows=[]
    for j,scenario in enumerate(scenarios):
        for i in range(count):
            sd=seed+j*count+i;roles=dealt_roles(sd)
            seats=[s for s in SEATS if roles[s]=='villager']
            focus=[seats[i%2]] if group=='villager' else seats if group=='dual' else [SEATS[i%6]]
            if scenario=='natural-mixed':
                labs=list(EXTERNAL)+['l4-v31','stress-v31'];random.Random(f'v33:{sd}:lineup').shuffle(labs)
            elif scenario=='coalition':
                labs=list(SOCIAL)+['l4-v31','stress-v31'];random.Random(f'v33:{sd}:social').shuffle(labs)
            else:labs=[scenario]*6
            assignment=dict(zip(SEATS,labs))
            for seat in focus:assignment[seat]='focus'
            rows.append(dict(seed=sd,scenario=scenario,answer=answers[i%len(answers)],focus=focus,assignment=assignment,kind='replacement'))
    for i in range(crossover):
        sd=seed+len(scenarios)*count+i
        # Version swap across factions; evaluate separately by assigned good side.
        rows.append(dict(seed=sd,scenario='direct-crossover',answer=answers[i%len(answers)],kind='crossover'))
    plan=dict(version=VERSION,kind='frozen-plan',rows=rows,group=group,bayes=bayes,model_sha256=model_sha256 or sha(ROOT/'v32/config/field_model.json'),limits='seed groups fixed before runs; synthetic pressure not field frequencies; no filtering based on candidate outcomes')
    plan['plan_sha256']=digest(plan)
    return plan

def check_plan(plan):
    h=plan['plan_sha256'];other={k:v for k,v in plan.items() if k!='plan_sha256'}
    if plan.get('bayes') not in ('on','off'):raise ValueError('invalid Bayes mode')
    if h!=digest(other) or plan['version']!=VERSION or plan['kind']!='frozen-plan':raise ValueError('invalid plan hash')
    seeds=[r['seed'] for r in plan['rows']]
    if len(set(seeds))!=len(seeds) or not seeds:raise ValueError('duplicate/empty seed groups')
    for r in plan['rows']:
        if r['answer'] not in ANSWERS or type(r['seed'])!=int:raise ValueError('bad row')
        if r['kind']=='replacement':
            a=r['assignment'];f=r['focus']
            if r['scenario'] not in SCENARIOS or set(a)!=set(SEATS) or not f or len(set(f))!=len(f) or set(f)!={s for s,x in a.items() if x=='focus'}:raise ValueError('bad focus')
            if any(v not in ('focus','l4-v31','stress-v31',*EXTERNAL,*SOCIAL,*PRESSURE,'three-alive') for v in a.values()):raise ValueError('bad opponent')
        elif r['kind']!='crossover' or r['scenario']!='direct-crossover':raise ValueError('bad crossover')
    return h

def game_metrics(game,focus):
    """Only after completion. Coverage comes from actual delivered events,
    not scenario name. Use no hidden information for selecting actions."""
    views=[];audit_game(game,collect=views)
    roles=game['roles'];c=Counter();claims={};intents={};reports={};history={};ballots={};alive=set(SEATS);votes=[];day=0
    for event in game['events']:
        d=event['round'];typ=event['event']
        if d!=day:
            day=d;intents={};ballots={}
        if typ=='notice':
            if event['status']=='night_info':
                import re
                alive.difference_update(re.findall(r'[1-6]号',event['message'] or ''))
            if event['status']=='vote_result':
                elim=event['name'];complete=set(ballots)==alive and all(v in alive and v!=x for x,v in ballots.items()) and plurality(ballots.values())==elim
                for seat in focus:c.update(ballot_metrics(roles,seat,ballots,alive,elim,complete,claims,intents))
                if elim:alive.discard(elim)
        elif event['valid'] and event['phase']=='discuss' and event['choices']:
            seat=event['seat'];ro,rep,retract,intent=signals(event['result'],seat,claims.get(seat,''),d)
            if retract:
                claims.pop(seat,None);c['recognized_retractions']+=1;c['retractions:'+roles[seat]]+=1
            elif ro:claims[seat]=ro
            if rep:
                if d>=2 and seat not in reports:c['late_report_speeches']+=1
                reports.setdefault(seat,set()).update(rep)
            if intent in alive-{seat}:intents[seat]=intent
        elif event['phase']=='vote':ballots[event['seat']]=event['result']
    for v,e,t in views:
        seat=e['seat']
        if seat not in focus:continue
        c['focus_actions']+=1;c['focus_invalid']+=int(not e['valid']);c['model_probes']+=len(t['probes']);c['timeouts']+=len(t['timeouts'])
        if e['phase']=='vote':
            choices=v['choices'];vr=v['role'];result=e['result']
            # Reconstruct relevant coverage at this actual focus vote only.
            active_claims={};historic=set();retracted=set();prior=False
            for n in v['notices']:
                if n['status']=='vote_result' and n['round']<v['round']:prior=True
                if n['status']!='discuss' or n['name'] not in SEATS:continue
                who=n['name'];ro,rep,ret,_=signals(n['message'],who,active_claims.get(who,''),n['round'])
                if ret:active_claims.pop(who,None);retracted.add(who)
                elif ro:active_claims[who]=ro
                if ro=='seer' and n['round']==1:historic.add(who)
            living=set(choices)|{seat}
            c['focus_vote_dual_claim']+=int(sum(active_claims.get(who)=='seer' for who in living)>=2)
            c['focus_vote_source_conflict']+=int(bool(retracted&historic&living) and prior)
            c['focus_vote_competing_source_conflict']+=int(bool(retracted&historic&living) and len(historic)>=2 and prior)
            c['focus_vote_three_alive']+=int(len(choices)==2)
            c['focus_vote_cross_round']+=int(prior)
            votes.append(dict(seat=seat,day=v['round'],input_sha256=t['input_sha256'],vote=result,valid=e['valid'],enemy_hit=bool(result in choices and faction(roles[result])!=faction(vr)),role=vr,three_alive=len(choices)==2))
    return dict(metrics=dict(c),votes=votes)

def compare_pair(row):
    old,new=row['B'],row['A']
    if old['roles']!=new['roles'] or old['seed']!=new['seed']:raise ValueError('not paired')
    focus=row['focus'];b=game_metrics(old,focus);a=game_metrics(new,focus)
    bv={(x['seat'],x['day'],x['input_sha256']):x for x in b['votes']};av={(x['seat'],x['day'],x['input_sha256']):x for x in a['votes']}
    common=set(bv)&set(av);bad=[];good=[];invalid=[]
    for k in sorted(common):
        x,y=bv[k],av[k]
        if x['enemy_hit'] and not y['enemy_hit']:bad.append(dict(old=x,new=y))
        if not x['enemy_hit'] and y['enemy_hit']:good.append(dict(old=x,new=y))
        if x['valid'] and not y['valid']:invalid.append(dict(old=x,new=y))
    faction_focus=faction(old['roles'][focus[0]])
    if any(faction(old['roles'][s])!=faction_focus for s in focus):raise ValueError('mixed focus')
    ow=old['winner']==faction_focus;nw=new['winner']==faction_focus
    return dict(seed=row['seed'],scenario=row['scenario'],answer=row['answer'],focus=focus,old_win=ow,new_win=nw,old=b,new=a,same_input_votes=len(common),enemy_to_non_enemy=bad,non_enemy_to_enemy=good,new_invalid_same_input=invalid,invalid_old=sum(old['invalid'].values()),invalid_new=sum(new['invalid'].values()),new_invalid_seats=[s for s in SEATS if new['invalid'].get(s,0)>old['invalid'].get(s,0)],old_win_to_loss=ow and not nw,old_loss_to_win=not ow and nw,events_changed=old['events']!=new['events'])

def score(pairs):
    c=Counter();b=Counter();a=Counter()
    for p in pairs:
        c.update(dict(pairs=1,baseline_wins=int(p['old_win']),candidate_wins=int(p['new_win']),old_win_to_loss=int(p['old_win_to_loss']),old_loss_to_win=int(p['old_loss_to_win']),same_input_votes=p['same_input_votes'],enemy_to_non_enemy=len(p['enemy_to_non_enemy']),non_enemy_to_enemy=len(p['non_enemy_to_enemy']),new_invalid_same_input=len(p['new_invalid_same_input']),invalid_old=p['invalid_old'],invalid_new=p['invalid_new'],pairs_with_new_invalid=int(bool(p['new_invalid_seats'])),changed_event_pairs=int(p['events_changed'])))
        b.update(p['old']['metrics']);a.update(p['new']['metrics'])
    return dict(counts=dict(c),baseline_metrics=dict(b),candidate_metrics=dict(a))

def run(plan,archive,baseline,candidate,out,python=sys.executable,timeout=30,calibration=None):
    check_plan(plan)
    if os.environ.get('PYTHONHASHSEED')!='0':raise ValueError('set PYTHONHASHSEED=0 before starting')
    model_path=Path(calibration) if calibration else ROOT/'v32/config/field_model.json'
    if sha(model_path)!=plan['model_sha256']:raise ValueError('model calibration hash mismatch')
    model=json.loads(model_path.read_text(encoding='utf-8'))
    if model.get('method')!='recognized_behavior_beta_1_1_train_only' or not isinstance(model.get('rates'),dict):raise ValueError('unsupported recognition-rate calibration')
    out=Path(out);out.mkdir(parents=True,exist_ok=False);dump(out/'plan.json',plan)
    from arena_lab.league import CONFIG
    CONFIG.update(WEREWOLF_BAYES_MODE=plan['bayes'],WEREWOLF_CSP_MODE=plan['bayes'],WEREWOLF_RELATION_SHADOW='shadow')
    reports=[];cross=[];start=file_fingerprint()
    with ExitStack() as st, (out/'games.jsonl').open('x',encoding='utf-8') as stream:
        pool=StrategyPool(st,archive,{'baseline':baseline,'candidate':candidate},python,timeout)
        pool.model=model
        for row in plan['rows']:
            seed=row['seed'];pool.answer=row['answer']
            if row['kind']=='replacement':
                games={}
                for arm,label in [('B','baseline'),('A','candidate')]:
                    assignment={s:label if x=='focus' else x for s,x in row['assignment'].items()}
                    games[arm]=pool.play(seed,assignment)
                r=dict(row,**games)
                reports.append(compare_pair(r))
            else:
                roles=dealt_roles(seed);games={}
                for key,good in [('B','baseline'),('A','candidate')]:
                    wolf='candidate' if good=='baseline' else 'baseline'
                    games[key]=pool.play(seed,{s:good if roles[s]!='wolf' else wolf for s in SEATS})
                r=dict(row,**games)
                b=games['B'];a=games['A'];ow=b['winner']=='good';nw=a['winner']=='good'
                cross.append(dict(seed=seed,answer=row['answer'],baseline_good_win=ow,candidate_good_win=nw,old_good_win_to_loss=ow and not nw,old_good_loss_to_win=not ow and nw,invalid_old=sum(b['invalid'].values()),invalid_new=sum(a['invalid'].values())))
            stream.write(json.dumps(r,ensure_ascii=False,separators=(',',':'))+'\n');stream.flush()
        meta=pool.metadata()
    if file_fingerprint()!=start:raise RuntimeError('strategic source changed')
    strata=defaultdict(list)
    for r in reports:
        strata[r['scenario']].append(r);strata['answer:'+r['answer']].append(r)
    report=dict(kind='strategy-benchmark-v33',version=VERSION,plan_sha256=plan['plan_sha256'],strategy_sha256=start,metadata=meta,model_sha256=plan['model_sha256'],summary=score(reports),strata={k:score(v) for k,v in strata.items()},pairs=reports,crossover=cross,raw_games_sha256=sha(out/'games.jsonl'),limits='closed-loop replacement results separate from direct faction swaps; coverage describes public recognition, not strategy-specific internal triggers; no real model API')
    dump(out/'report.json',report);return report
