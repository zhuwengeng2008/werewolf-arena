"""Seat-local dynamic opponents. Purpose-keyed randomness, no hidden labels.

These are pressure generators, not a claim of calibrated optimal play. They
share the same V2.1 judge, but use a larger behavioral family and respond to
actual prior speeches and sealed, settled ballots.
"""
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import permutations
import math
import random
import re
from arena.game import ROLES, SEATS, plurality, terminal
from .signals import parse

MODES = ('l4', 'stress', 'l4-v31', 'stress-v31')

STYLES = ('adaptive','guardian','counter','opportunist','dissenter','chaotic')

@lru_cache(maxsize=1)
def worlds(): return tuple(sorted(set(permutations(ROLES))))


def keyed(seed, seat, day, phase, purpose):
    return random.Random(f'lab3:{seed}:{seat}:{day}:{phase}:{purpose}')


class Evidence:
    def __init__(self, view, *, contextual=False):
        self.claims={}; self.reports=defaultdict(dict); self.conflicts=set();self.retracted=set();self.saved={}
        self.intents={};self.dead=set();self.mate=None;self.checks={};self.save=None;self.poison=None
        self.speeches={};self.identity_suspects=defaultdict(set);self.supports=defaultdict(set);self.challenges=defaultdict(set);self.anchors=defaultdict(set);self.changes=set();self.intent_order={};self.affirmed={}
        self.live_order=[];self.ballots=defaultdict(dict);self.closed=set();self.private=[];self.pressure_before={}
        self.claim_day={};self.claim_pressure={};self.seen=set()
        night = view.action in ('skill','wolf_speech')
        for index,n in enumerate(view.notices):
            if n.round>view.round or (night and n.round==view.round and n.status in ('discuss','vote','vote_result','night_info','result')):continue
            if contextual and night and n.round==view.round and n.status=='skill_result':continue
            key=(n.status,n.round,n.name,n.message)
            if key in self.seen:continue
            self.seen.add(key);text=n.message or ''
            if n.status=='start' and view.role=='wolf' and n.name==view.seat:
                m=re.fullmatch(r'你的队友是([1-6]号)',text)
                if m:self.mate=m[1]
            elif n.status=='skill_result' and view.role=='seer':
                m=re.fullmatch(r'([1-6]号)是(狼人|好人)',text)
                if m and m[1]==n.name:self.checks[m[1]]='wolf' if m[2]=='狼人' else 'good'
            elif n.status=='skill_result' and view.role=='witch':
                m=re.fullmatch(r'女巫(救|毒)了([1-6]号)',text)
                if m:
                    if m[1]=='救':self.save=m[2]
                    else:self.poison=m[2]
            elif n.status=='wolf_speech' and view.role=='wolf' and n.round==view.round and n.name==self.mate:
                m=re.fullmatch(r'今晚刀([1-6]号)[。.]?',text)
                if m:self.private.append(m[1])
            elif n.status in ('night_info','vote_result'):
                if '出局' in text:self.dead.update(re.findall(r'[1-6]号',text))
                if n.status=='vote_result':self.closed.add(n.round)
            elif n.status=='discuss' and n.name in SEATS:
                s=n.name; sig=parse(text,self.claims.get(s,''),n.round,s,contextual=contextual)
                prior_pressure=tuple(sorted(sp for sp,reps in self.reports.items() if sp!=s and sp not in self.dead and reps.get(s)=='wolf'))
                self.pressure_before[n.round,s]=prior_pressure
                if sig.retract:
                    self.claims.pop(s,None);self.reports.pop(s,None);self.saved.pop(s,None);self.retracted.add(s)
                    if contextual:self.conflicts.discard(s)
                if sig.role:
                    if self.claims.get(s)!=sig.role:
                        self.claim_day[s]=n.round;self.claim_pressure[s]=prior_pressure
                        if contextual:
                            self.reports.pop(s,None);self.saved.pop(s,None);self.conflicts.discard(s)
                    self.claims[s]=sig.role;self.retracted.discard(s)
                for t,side in sig.reports:
                    if t==s:continue
                    old=self.reports[s].setdefault(t,side)
                    if old!=side:self.conflicts.add(s)
                if sig.saved and self.claims.get(s)=='witch':self.saved[s]=sig.saved
                if s not in self.dead and n.round not in self.closed:
                    self.speeches[n.round,s]=text;self.intents[n.round,s]=sig.intent
                    self.intent_order[n.round,s]=index
                    if n.round==view.round:
                        self.live_order.append(s)
                        self.supports[s]=set(sig.supports)-set(sig.challenges)
                        self.challenges[s]=set(sig.challenges)
                        self.anchors[s]=set(sig.anchors)
                        self.identity_suspects[s]=set(sig.identity_suspects)
                        if sig.vote_change:self.changes.add(s)
                        if n.round not in self.closed:self.affirmed[s]=sig.role
            elif n.status=='vote' and n.name in SEATS and text in SEATS:
                self.ballots[n.round].setdefault(n.name,set()).add(text)
        self.current={s:t for (d,s),t in self.intents.items() if d==view.round and s not in self.dead and t in SEATS and t not in self.dead and s!=t}
        self.prior={d:{s:next(iter(ts)) for s,ts in votes.items() if len(ts)==1} for d,votes in self.ballots.items() if d<view.round and d in self.closed}
        self.alive=set(SEATS)-self.dead
        if view.choices and view.action in ('discuss','vote'):self.alive=set(view.choices)|{view.seat}

    def claimants(self,role):return {s for s,r in self.claims.items() if r==role and s not in self.dead}
    def black_sources(self,t):return tuple(sorted(s for s in self.claimants('seer') if s!=t and self.reports[s].get(t)=='wolf' and s not in self.conflicts))
    def pressure(self,t):return sum(v==t for v in self.current.values())+2*len(self.black_sources(t))

    def coalition(self, target, risk, excluded=None):
        """Current public vote support, weighted by the listener's suspicions."""
        score=0.0
        for speaker in sorted(self.alive-{excluded}):
            weight=1-risk.get(speaker,.4)
            intent=self.current.get(speaker)
            if intent==target:
                score+=weight
            elif not intent and speaker!=target:
                for lead in sorted(self.supports[speaker]):
                    if self.current.get(lead)==target and lead in self.alive:
                        score+=.35*weight*(1-risk.get(lead,.4))
                        break
        return score

    def goldwater_strength(self,target,risk):
        """Only an explicit active seer report can give public goldwater weight."""
        return sum(.55*(1-risk.get(source,.4)) for source in sorted(self.claimants('seer'))
                   if source not in self.conflicts and self.reports[source].get(target)=='good')

    def eligible_support(self,target,excluded):
        return {s for s,t in self.current.items() if t==target and s not in excluded}


def opponent(style, seed, seat, model=None, mode='l4'):
    if mode not in MODES:raise ValueError('unknown continuation mode')
    return TacticalBot(style,seed,seat,model,contextual=mode.endswith('-v31'))


def beliefs(view,e,style,contextual=False,model=None):
    """Small hypothetical world distribution. Soft weights are deliberately
    varied stress parameters, not statistical estimates of real roles."""
    if contextual and view.role!='wolf':
        from .contextual_good import good_worlds
        return good_worlds(view,e,style,model,worlds())
    result=[];alive=e.alive; total=0.0
    for roles in worlds():
        w=dict(zip(SEATS,roles))
        if w[view.seat]!=view.role or (e.mate and w[e.mate]!='wolf'):continue
        if any((w[t]=='wolf')!=(side=='wolf') for t,side in e.checks.items()):continue
        if view.action in ('vote','discuss') and view.choices and terminal(w,alive):continue
        weight=1.0
        for s,r in e.claims.items():
            weight*=1.8 if w[s]==r else 1.0 if w[s]=='wolf' else .20
            if r=='seer' and w[s]=='seer' and s not in e.conflicts:
                for t,side in e.reports[s].items():
                    matches=(w[t]=='wolf')==(side=='wolf')
                    weight*=1.5 if matches else .15
            # Both true and false seers can respond to being black-checked.
            # No ordering-only penalty. Evidence is counted per owner/target.
        for d,vs in e.prior.items():
            for s,t in vs.items():
                if w[s]=='wolf' and w[t]=='wolf':weight*=.80
        if style=='dissenter':weight=math.sqrt(weight)
        if style=='chaotic':weight=weight**.25
        result.append((w,weight));total+=weight
    return [(w,p/total) for w,p in result] if total else []


class TacticalBot:
    def __init__(self,style,seed,seat,model=None,*,contextual=False):
        if style not in STYLES or seat not in SEATS:raise ValueError('unknown tactical style or seat')
        self.style=style;self.seed=seed;self.seat=seat;self.model=model or {};self.contextual=contextual

    def rate(self,key,default):
        row=self.model.get('rates',{}).get(key,{})
        # Tiny denominators aren't treated as precise. Shrink toward a stress
        # default; do not use held-out observations or individual identities.
        n=row.get('n',0);p=row.get('mean',default)
        return min(.98,max(.02,(n*p+8*default)/(n+8)))

    def draw(self,v,purpose):return keyed(self.seed,self.seat,v.round,v.action,purpose).random()
    def pick(self,v,scores,choices,purpose):
        options=sorted(set(choices));top=max(scores[s] for s in options)
        return keyed(self.seed,self.seat,v.round,v.action,purpose).choice([s for s in options if abs(scores[s]-top)<1e-9])

    def joint_value(self,v,e,ws,risk):
        """Bounded correlated vote hypotheses. Exact plurality, rough nonterminal
        continuation for opponents only; not a production policy-value oracle."""
        if self.contextual:
            from .contextual_good import joint_values
            return joint_values(self,v,e,ws,risk,worlds())
        living=set(v.choices)|{v.seat};out={t:0.0 for t in v.choices}
        honor=self.rate('intent_honor:good',.72)
        for w,p in ws:
            wolves={s for s in living if w[s]=='wolf'}
            for follow,weight in ((True,honor),(False,1-honor)):
                good=living-wolves
                # Common target creates correlated wolves, not independent draws.
                focus=Counter(t for s,t in e.current.items() if s in living and t in living)
                wolf_target=max(sorted(good),key=lambda t:(focus[t],int(e.claims.get(t)=='seer'),-risk[t],t)) if good else None
                votes=[]
                for s in sorted(living-{v.seat}):
                    opts=living-{s};stated=e.current.get(s)
                    if s in wolves:
                        t=stated if follow and stated in opts and self.style=='opportunist' else wolf_target
                        if t not in opts:t=sorted(opts)[0]
                    elif follow and stated in opts:t=stated
                    else:t=max(sorted(opts),key=lambda t:(risk[t]+.10*focus[t],t))
                    votes.append(t)
                for t in out:
                    ex=plurality(votes+[t]);remain=living-{ex};winner=terminal(w,remain)
                    if winner:value=float(winner=='good')
                    elif v.round>=4:value=0.0
                    elif ex in wolves:value=.85
                    elif ex is None:value=.25
                    else:value=.12
                    out[t]+=p*weight*value
        return out

    def good_target(self,v,e,ws,risk):
        options=tuple(t for t in v.choices if t in SEATS and t!=v.seat)
        verified=tuple(t for t in options if e.checks.get(t)=='wolf')
        choices=verified or tuple(t for t in options if e.checks.get(t)!='good') or options
        values=self.joint_value(v,e,ws,risk) if ws and len(v.choices)<=5 else {t:0.0 for t in options}
        focus=Counter(t for s,t in e.current.items() if s!=v.seat)
        scores={t:.65*risk[t]+.65*values[t]+.055*focus[t] for t in options}
        if self.contextual:
            ceiling=max((scores[t] for t in choices),default=0.0)
            for t in options:
                coordination=e.coalition(t,risk,v.seat)
                verified_support=sum(1 for s in e.eligible_support(t,{v.seat}) if e.checks.get(s)=='good')
                # Coordination breaks close ties only.  A public coalition or
                # goldwater report cannot override a clearly stronger private
                # world hypothesis.
                if scores[t]>=ceiling-.08:
                    scores[t]+=.035*coordination-.035*e.goldwater_strength(t,risk)+.05*verified_support
        if self.style=='guardian':
            for t in options:scores[t]+=.1*len(e.black_sources(t))-.2*(e.claims.get(t)=='witch' and not e.black_sources(t))
        if self.style=='dissenter':
            for t in options:scores[t]-=.07*focus[t]
        if self.style=='chaotic':
            for t in options:scores[t]+=.5*keyed(self.seed,self.seat,v.round,v.action,'noise:'+t).random()
        declared=e.current.get(v.seat)
        if v.action=='vote' and declared in choices and self.draw(v,'honor')<self.rate('intent_honor:good',.7):scores[declared]+=.13
        return self.pick(v,scores,choices,'good-target')

    def contextual_wolf(self,v,e,risk,targets):
        mate=e.mate
        current=e.current.get(v.seat)
        public={t:e.eligible_support(t,{v.seat,mate}) for t in v.choices}
        pressure=e.black_sources(v.seat)
        own_claim=e.claims.get(v.seat)=='seer'
        mate_claim=e.claims.get(mate)=='seer'
        mate_plan=e.current.get(mate)
        score={t:(1.25*len(public[t])+.7*(t==mate_plan)+.8*(t in pressure)
                   +.6*(e.claims.get(t)=='seer')-.45*(e.claims.get(t)=='witch'))
               for t in targets}
        chosen=self.pick(v,score,targets,'wolf-plan')
        attack=e.eligible_support(mate,{v.seat,mate})
        lead=max((len(public[t]) for t in targets),default=0)
        threatened=mate in v.choices and len(attack)>=2 and bool(e.black_sources(mate))
        # With both wolf votes available, an existing route to a tie or an
        # alternative exile is worth preserving before spending a teammate.
        can_rescue=lead+2>=len(attack)
        cut=threatened and not own_claim and self.style in ('dissenter','opportunist','chaotic')
        bus=cut and not can_rescue
        if v.action=='vote':
            if bus:return mate
            if current in targets and current!=chosen:
                own_time=e.intent_order.get((v.round,v.seat),-1)
                late={s for s in public[chosen] if e.intent_order.get((v.round,s),-1)>own_time}
                closes_gap=len(public[chosen])>len(public[current])
                if late and closes_gap:return chosen
                if self.draw(v,'wolf-honor')<self.rate('intent_honor:wolf',.65):return current
            return chosen
        counter=bool(pressure) and not mate_claim and self.style in ('adaptive','counter','opportunist')
        opener=(not mate_claim and mate is not None and v.seat<mate and v.round==1
                and self.style!='dissenter' and self.draw(v,'bluff')<self.rate('seer_claim:wolf',.20))
        if own_claim or counter or opener:
            existing=dict(e.reports.get(v.seat,{}))
            fake=next((s for s in pressure if s in targets and s not in existing),None)
            if fake is None:
                fake=next((s for s in sorted(targets,key=lambda t:(-score[t],t)) if s not in existing),None)
            if fake and len(existing)<v.round:
                side='good' if opener and not counter and not public[fake] else 'wolf'
                existing[fake]=side
            reports='。'.join('查验'+s+'是'+('狼人' if side=='wolf' else '好人')
                             for s,side in existing.items())
            checks='。'+reports+'。' if reports else '。'
            why='我不同意前面对我的报验，先核对两边的查验。' if counter else ''
            return '我是预言家'+checks+why+'我今天投'+chosen+'。'
        if bus:
            return f'{mate}的报验和当前归票需要核对。我今天投{mate}。'
        if cut:
            return f'我质疑{mate}的报验依据，但目前先核对{chosen}的发言。我今天投{chosen}。'
        if mate_claim and mate_plan==chosen and chosen in e.reports.get(mate,{}):
            return f'我暂时站边{mate}。{chosen}在公开报验里，先听其对查验的回应。我今天投{chosen}。'
        if public[chosen]:
            anchor=sorted(public[chosen])[0]
            return f'{anchor}已提出投{chosen}。我同意先集中核对这个位置。我今天投{chosen}。'
        return f'{chosen}的表态还需要核对。我今天投{chosen}。'

    def act(self,v):
        if v.seat!=self.seat:raise ValueError('seat mismatch')
        e=Evidence(v,contextual=self.contextual);ws=beliefs(v,e,self.style,self.contextual,self.model);risk={s:sum(p for w,p in ws if w[s]=='wolf') if ws else .4 for s in SEATS}
        options=tuple(t for t in v.choices if t in SEATS and t!=v.seat)
        if v.action=='discuss' and not options:
            if v.role=='seer' and e.checks:return '我是预言家。'+'。'.join('查验'+t+'是'+('狼人' if side=='wolf' else '好人') for t,side in e.checks.items())+'。请核对真实报验和票型。'
            return '遗言：请结合已公开的发言和实票，不把猜测当查验。'
        if v.role=='wolf':
            targets=tuple(t for t in options if t!=e.mate)
            if not targets:targets=options or v.choices
            if not targets:return None
            if v.action in ('skill','wolf_speech'):
                priorities={t:sum(p*(2.5*(w[t]=='seer')+1.4*(w[t]=='witch')) for w,p in ws)
                            -.25*e.pressure(t) for t in targets}
                proposed=next((t for t in reversed(e.private) if t in targets),None)
                t=proposed or self.pick(v,priorities,targets,'knife')
                return '今晚刀'+t+'。' if v.action=='wolf_speech' else t
            if self.contextual:
                return self.contextual_wolf(v,e,risk,targets)
            focus=Counter(t for s,t in e.current.items() if s!=v.seat)
            # Adapt to threats and teammate's publicly expressed position.
            scores={t:1.2*focus[t]+1.3*(e.claims.get(t)=='seer')+.6*(t in e.black_sources(v.seat))-.4*(e.claims.get(t)=='witch') for t in targets}
            mate=e.mate;claimed=e.claims.get(v.seat)=='seer';mate_claimed=e.claims.get(mate)=='seer'
            pressure=e.black_sources(v.seat)
            counter=bool(pressure) and not mate_claimed and self.style in ('counter','adaptive','opportunist')
            initial_claim=not mate_claimed and (mate is None or v.seat<mate) and self.draw(v,'bluff')<self.rate('seer_claim:wolf',.20)
            bluff=claimed or counter or initial_claim
            if self.style=='counter' and pressure and not mate_claimed:bluff=True
            if self.style=='dissenter' and not claimed:bluff=False
            # Bus only with real public pressure, not because the judge says mate will die.
            bus=(mate in options and e.pressure(mate)>=3 and e.pressure(mate)>max([e.pressure(t) for t in targets] or [0]) and self.style in ('opportunist','dissenter','chaotic') and not claimed)
            if bus:t=mate
            else:
                mate_intent=e.current.get(mate)
                if mate_intent in scores and self.draw(v,'team-align')<self.rate('wolf_same_vote',.75):scores[mate_intent]+=2.2
                t=self.pick(v,scores,targets,'wolf-target')
            if v.action=='vote':
                declared=e.current.get(v.seat)
                if declared in targets and not bus and self.draw(v,'wolf-honor')<self.rate('intent_honor:wolf',.65):return declared
                return t
            if bluff and not bus:
                old=dict(e.reports.get(v.seat,{}));acc=next((x for x in pressure if x in targets),None)
                target=acc or t
                if target not in old and len(old)<v.round:old[target]='wolf'
                if not old:old[target]='wolf'
                # Stable previously stated reports, no private knife or teammate disclosure.
                reports='。'.join('查验'+x+'是'+('狼人' if side=='wolf' else '好人') for x,side in old.items())
                return '我是预言家。'+reports+'。'+('前面有人查杀我，我必须回应。' if counter else '')+'我今天投'+t+'。'
            if bus:return f'{mate}的报验和当前归票压力需要处理。我今天投{mate}。'
            return f'{t}的公开说法和归票依据值得核对。我今天投{t}。'
        if v.action=='skill' and v.role=='seer':
            targets=tuple(t for t in options if t not in e.checks) or options
            scores={t:risk[t]*(1-risk[t])+.08*e.pressure(t)+.13*(e.claims.get(t)=='seer') for t in targets}
            return self.pick(v,scores,targets,'check')
        if v.action=='skill' and v.role=='witch':
            saves=[x for x in v.choices if x.startswith('救')];poisons=[x[1:] for x in v.choices if x.startswith('毒')]
            if saves and (v.round==1 or saves[0][1:]==v.seat or risk.get(saves[0][1:],.5)<.50):return saves[0]
            if poisons:
                t=self.pick(v,risk,poisons,'poison');threshold=.72 if self.style in ('guardian','adaptive') else .85
                if risk[t]>=threshold:return '毒'+t
            return '不使用'
        if not options:return None
        t=self.good_target(v,e,ws,risk)
        if v.action=='vote':return t
        if v.role=='seer' and e.checks:
            known_wolf=any(s in options and side=='wolf' for s,side in e.checks.items());protect=any(s in options and side=='good' and e.pressure(s)>0 for s,side in e.checks.items())
            reveal=(e.claims.get(v.seat)=='seer' or known_wolf or protect or bool(e.black_sources(v.seat)) or v.round>1 or self.draw(v,'seer-reveal')<self.rate('seer_claim:seer',.65))
            if reveal:
                text='我是预言家。'+'。'.join('查验'+s+'是'+('狼人' if side=='wolf' else '好人') for s,side in e.checks.items())+'。'
                if protect:text+='已验好人不应被当前票向误推。'
                return text+'我今天投'+t+'。'
        if v.role=='witch':
            reveal=e.claims.get(v.seat)=='witch' or e.pressure(v.seat)>=2 or (e.save in options and e.pressure(e.save)>0)
            if reveal:
                text='我是女巫。'+('我用解药救了'+e.save+'，银水不是金水。' if e.save else '')
                return text+'我今天投'+t+'。'
        if self.style=='chaotic' and v.role=='villager' and e.pressure(v.seat)>=2 and self.draw(v,'abnormal')<.22:
            return f'我是预言家。查验{t}是狼人。我今天投{t}。'
        if self.contextual:
            sources=e.black_sources(t)
            if sources:
                source=min(sources,key=lambda s:(risk[s],s))
                stance=f'{source}报{t}查杀，这条报验可以核对。'
                if source in e.black_sources(v.seat):stance=''
                if stance:return stance+f'我今天投{t}。'
            if e.black_sources(v.seat):
                source=e.black_sources(v.seat)[0]
                return f'我不认可{source}对我的查杀。请比较两边报验和当前归票。我今天投{t}。'
            supporters=sorted(e.eligible_support(t,{v.seat}))
            if supporters:
                return f'{supporters[0]}已表示投{t}。请其他人说明是否能集中，我今天投{t}。'
        if e.black_sources(v.seat):return f'对我的查杀只是玩家声明，不是官方事实。请比较报验矛盾和归票风险。我今天投{t}。'
        return f'结合当前公开票向与身份声明，我今天投{t}，请集中核对这个目标的理由。'


def lineup(seed,mode):
    pools={'l4':['adaptive','guardian','counter','opportunist','dissenter','adaptive'],
           'stress':['counter','opportunist','chaotic','guardian','dissenter','chaotic']}
    base=mode.removesuffix('-v31')
    pool=list(pools[base]);random.Random(f'lab3:{seed}:{base}:lineup').shuffle(pool)
    return dict(zip(SEATS,pool))
