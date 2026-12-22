"""Offline metrics and paired mixed-opponent benchmark; labels used after play."""
from collections import Counter,defaultdict
from arena.game import Referee, SEATS, faction, dealt_roles, plurality, terminal
from arena.modes import lineup as old_lineup, make_bot
from .tactical import TacticalBot, lineup, Evidence
from .signals import parse
from .corpus import prefixes, splits
from .league import summarize


def behavior(replay):
    """Observable coverage diagnostics; hidden labels are postgame only."""
    roles=replay['roles']; alive=set(SEATS);stats=Counter();claims={};reports=defaultdict(dict);intents={};votes={};seen=set();checks=defaultdict(dict);saved={};current_day=0
    for e in replay['events']:
        day=e['round'];typ=e['event'];s=e.get('name') if typ=='notice' else e.get('seat');text=e.get('message') if typ=='notice' else e.get('result')
        if typ=='notice':
            status=e['status']
            if status=='skill_result' and len(e['recipients'])==1:
                who=e['recipients'][0]
                if roles[who]=='seer' and text:
                    import re
                    m=re.fullmatch(r'([1-6]号)是(狼人|好人)',text)
                    if m:checks[who][m[1]]=m[2]
                if roles[who]=='witch' and text and text.startswith('女巫救了'):saved[who]=text[-2:]
            if status in ('night_info','vote_result') and '出局' in (text or ''):
                import re
                alive.difference_update(re.findall(r'[1-6]号',text))
            if status=='vote_result':
                ballots=votes.get(day,{})
                wolf_votes=[t for x,t in ballots.items() if roles[x]=='wolf']
                if len(wolf_votes)==2:
                    stats['two_wolf_ballots']+=1;stats['wolf_joint_same_target']+=int(wolf_votes[0]==wolf_votes[1])
                if '平票' in (text or ''):stats['ties']+=1
            continue
        if typ!='action' or not e['valid']:continue
        if e['phase']=='discuss' and s in alive and e['choices']:
            stats['live_speeches']+=1
            before_claims=dict(claims);old=claims.get(s,'');sig=parse(text,old,day,s,contextual=True)
            black=[sp for sp,reps in reports.items() if sp!=s and sp in alive and reps.get(s)=='wolf' and claims.get(sp)=='seer']
            if sig.role=='seer' and old!='seer':
                stats['seer_claim_new_'+roles[s]]+=1
                if black:stats['counterclaim_'+roles[s]]+=1
                if roles[s]=='seer' and any(side=='好人' and t in alive and t in intents.get(day,{}).values() for t,side in checks[s].items()):stats['gold_protection_reveal']+=1
            if sig.role=='witch' and old!='witch':
                stats['witch_claim_new_'+roles[s]]+=1
                if roles[s]=='witch' and saved.get(s) in intents.get(day,{}).values():stats['silver_protection_reveal']+=1
            stats['recognized_support']+=len(sig.supports)
            stats['recognized_challenge']+=len(sig.challenges)
            stats['recognized_anchor']+=len(sig.anchors)
            stats['recognized_identity_suspects']+=len(sig.identity_suspects)
            if sig.supports:stats['speakers_with_support']+=1
            if sig.challenges:stats['speakers_with_challenge']+=1
            if sig.role:claims[s]=sig.role
            if sig.retract:claims.pop(s,None);reports.pop(s,None)
            for t,side in sig.reports:reports[s][t]=side
            if len([x for x in claims if claims[x]=='seer' and x in alive])>=2 and day not in seen:seen.add(day);stats['contested_seer_days']+=1
            if sig.intent in alive-{s}:intents.setdefault(day,{})[s]=sig.intent;stats['recognized_intents']+=1
        elif e['phase']=='vote':
            t=e['result'];votes.setdefault(day,{})[s]=t;stats['votes']+=1
            if roles[s]=='wolf' and roles[t]=='wolf':stats['wolf_bus_votes']+=1
            if roles[s]=='wolf':
                stats['wolf_votes']+=1
                stats['wolf_votes_mate' if roles.get(t)=='wolf' else 'wolf_votes_good']+=1
            if roles[s]!='wolf':
                stats['good_votes']+=1
                stats['good_hits']+=int(roles[t]=='wolf')
                stats['good_votes_'+roles[s]]+=1
                stats['good_hits_'+roles[s]]+=int(roles[t]=='wolf')
            if s in intents.get(day,{}):
                stats['comparable_intents']+=1
                changed=t!=intents[day][s]
                stats['changed_vote']+=int(changed)
                if changed and roles[s]=='wolf':stats['wolf_changed_vote']+=1
    return dict(stats)


def arm_votes(replay,assignment):
    """Score actual votes per competing arm/role, never mix the opponent's
    good-role hits into the candidate's good-role metric."""
    out=defaultdict(Counter);roles=replay['roles']
    for e in replay['events']:
        if e['event']!='action' or e['phase']!='vote' or not e['valid']:continue
        s=e['seat'];t=e['result'];r=roles[s];arm=assignment[s];c=out[arm]
        c['votes:'+r]+=1;c['enemy_hits:'+r]+=int((roles[t]=='wolf')!=(r=='wolf'))
        if r!='wolf':c['good_votes']+=1;c['good_wolf_hits']+=int(roles[t]=='wolf')
    return {a:dict(c) for a,c in sorted(out.items())}


def bot_pair(seed,model,mode='l4',record=False):
    roles=dealt_roles(seed);new=lineup(seed,mode);base=mode.removesuffix('-v31');old=old_lineup(seed,'l2' if base=='l4' else 'l3');rows=[]
    contextual=mode.endswith('-v31')
    for good_version in ('A','B'):
        assignment={s:good_version if roles[s]!='wolf' else ('B' if good_version=='A' else 'A') for s in SEATS}
        bots={s:TacticalBot(new[s],seed,s,model,contextual=contextual) if assignment[s]=='A' else make_bot(seed,s,old[s]) for s in SEATS}
        r=Referee(seed,bots,True).run();row=dict(seed=seed,mode=mode,good_version=good_version,winner=r['winner'],a_win=(r['winner']=='good')==(good_version=='A'),roles=roles,assignment=assignment,invalid=r['invalid'],traces={},behavior=behavior(r),reason=r['reason'],arm_votes=arm_votes(r,assignment))
        if record:row['events']=r['events']
        rows.append(row)
    return rows


def bot_benchmark(seeds,model,mode):
    rows=[bot_pair(seed,model,mode) for seed in seeds]
    counts=Counter()
    for pair in rows:
        for r in pair:counts.update(r['behavior'])
    return dict(kind='tactical-vs-legacy-rule-proxy',mode=mode,summary=summarize(rows),behavior=dict(counts),rows=rows)


def field_audit(rooms,model,mode='l4-v31'):
    """Historical actual villager views only. Fixed-other-ballot comparisons
    are descriptive one-vote counterfactuals, not causal match-win estimates.
    """
    out={}
    for split,rs in splits(rooms).items():
        rows=[];counts=Counter()
        for r in rs:
            roles=r['labels']['roles'];actual={e['day']:e for e in r['public'] if e['kind']=='ballot'}
            for v in prefixes(r):
                if roles[v.seat]!='villager' or v.round not in actual:continue
                e=actual[v.round];vs=dict(e['ballots']);old=vs.get(v.seat)
                if old not in v.choices:counts['unscored_invalid_historical']+=1;continue
                new=TacticalBot('adaptive',r['room'],v.seat,model,contextual=mode.endswith('-v31')).act(v)
                if new not in v.choices:raise ValueError('invalid predicted vote')
                old_ex=plurality(vs.values());cf=dict(vs);cf[v.seat]=new;new_ex=plurality(cf.values())
                old_terminal=terminal(roles,set(e['alive_before'])-{old_ex});new_terminal=terminal(roles,set(e['alive_before'])-{new_ex})
                row=dict(room=r['room'],day=v.round,seat=v.seat,historical=old,proposal=new,historical_wolf=roles[old]=='wolf',proposal_wolf=roles[new]=='wolf',historical_exile=old_ex,proposal_exile_fixed_others=new_ex,historical_exile_wolf=roles.get(old_ex)=='wolf',proposal_exile_wolf=roles.get(new_ex)=='wolf',historical_immediate_terminal=old_terminal,proposal_immediate_terminal=new_terminal)
                rows.append(row);counts['scored']+=1
                for k in ('historical_wolf','proposal_wolf','historical_exile_wolf','proposal_exile_wolf'):counts[k]+=int(row[k])
                counts['agreement']+=int(old==new);counts['changed_exile']+=int(old_ex!=new_ex)
                counts['immediate_good_to_wolf']+=int(old_terminal=='good' and new_terminal=='wolf')
        out[split]=dict(summary=dict(counts),rows=rows)
    return dict(kind='public-prefix-villager-descriptive',policy_mode=mode,splits=out,limit='actual receipt timing unavailable; labels and other actual votes used only after proposal; no long-run win inference')
