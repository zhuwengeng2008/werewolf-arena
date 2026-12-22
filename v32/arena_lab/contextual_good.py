"""Role-conditioned behavior hypotheses for training opponents only.

We deliberately keep nonzero probability for every rule-compatible role world.
The fitted declaration frequencies are recognition-rate priors, not calibrated
role probabilities. In a vote forecast each hypothetical listener knows its
own role and public history, NOT the evaluating bot's private receipts or the
other hidden good roles. Continuation values remain coarse stress assumptions.
"""
from collections import Counter, defaultdict
import math
from arena.game import SEATS, plurality, terminal


def claim_rate(model, claimed, actual):
    base = ({'seer':.65, 'wolf':.20, 'witch':.05, 'villager':.05} if claimed=='seer'
            else {'witch':.25, 'wolf':.12, 'seer':.05, 'villager':.05})[actual]
    row=(model or {}).get('rates',{}).get(claimed+'_claim:'+actual,{})
    n=row.get('n',0);p=row.get('mean',base)
    # Shrink small samples heavily; role lying remains a possible explanation.
    return min(.95,max(.025,(n*p+16*base)/(n+16)))


def public_weight(w,e,style,model):
    value=1.0
    for s,r in e.claims.items():
        value*=claim_rate(model,r,w[s])
        if r=='seer' and w[s]=='seer' and s not in e.conflicts:
            for t,side in e.reports[s].items():
                value*=1.5 if (w[t]=='wolf')==(side=='wolf') else .15
    for votes in e.prior.values():
        for s,t in votes.items():
            if w[s]=='wolf' and w[t]=='wolf':value*=.80
    if style=='dissenter':value=math.sqrt(value)
    if style=='chaotic':value=value**.25
    return value


def good_worlds(view,e,style,model,deck):
    result=[];total=0.0
    for roles in deck:
        w=dict(zip(SEATS,roles))
        if w[view.seat]!=view.role:continue
        if any((w[t]=='wolf')!=(side=='wolf') for t,side in e.checks.items()):continue
        if view.action in ('vote','discuss') and view.choices and terminal(w,e.alive):continue
        p=public_weight(w,e,style,model);result.append((w,p));total+=p
    return [(w,p/total) for w,p in result] if total else []


def public_listener_risks(e,living,deck,style,model):
    """Aggregate each possible listener's public-only belief, conditional on
    their own role. No evaluator private checks or hidden future history used.
    """
    mass=defaultdict(float);wolves=defaultdict(Counter)
    for roles in deck:
        w=dict(zip(SEATS,roles))
        if terminal(w,living):continue
        p=public_weight(w,e,style,model)
        ws=[s for s in SEATS if w[s]=='wolf']
        for s in sorted(living):
            if w[s]=='wolf':continue
            key=(s,w[s]);mass[key]+=p
            for t in ws:wolves[key][t]+=p
    return {k:{t:wolves[k][t]/p for t in SEATS} for k,p in mass.items()}


def joint_values(bot,v,e,ws,risk,deck):
    living=set(v.choices)|{v.seat};out={t:0.0 for t in v.choices}
    honor=bot.rate('intent_honor:good',.72)
    public=public_listener_risks(e,living,deck,bot.style,bot.model)
    focus=Counter(t for s,t in e.current.items() if s in living and t in living)
    # Listener predictions are fixed for a seat/role/public prefix; a latent
    # world's other hidden good roles cannot steer that listener's vote.
    predicted={}
    for (s,r),p in public.items():
        if s==v.seat:continue
        options=sorted(living-{s})
        # A seer's *own declared* checks are relevant to its forecast, but
        # we do not grant that seat access to the hypothetical true deck.
        if r=='seer' and e.claims.get(s)=='seer' and s not in e.conflicts:
            reports=e.reports[s]
            options=[t for t in options if reports.get(t)=='wolf'] or [t for t in options if reports.get(t)!='good'] or options
        predicted[s,r]=max(options,key=lambda t:(p[t]+.10*focus[t],t))
    for w,p in ws:
        wolves={s for s in living if w[s]=='wolf'};good=living-wolves
        wolf_target=max(sorted(good),key=lambda t:(focus[t],int(e.claims.get(t)=='seer'),t))
        for follow,weight in ((True,honor),(False,1-honor)):
            votes=[]
            for s in sorted(living-{v.seat}):
                opts=living-{s};stated=e.current.get(s)
                if s in wolves:
                    t=stated if follow and stated in opts and bot.style=='opportunist' else wolf_target
                    if t not in opts:t=sorted(opts)[0]
                elif follow and stated in opts:t=stated
                else:t=predicted[s,w[s]]
                votes.append(t)
            for t in out:
                ex=plurality(votes+[t]);winner=terminal(w,living-{ex})
                if winner:value=float(winner=='good')
                elif v.round>=4:value=0.0
                elif ex in wolves:value=.85
                elif ex is None:value=.25
                else:value=.12
                out[t]+=p*weight*value
    return out
