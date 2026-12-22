"""Local, sourced public-account lifecycle; never a hidden-role classifier.

An opening explicit report and a later direct self-description are two
observations, not two verified roles. Keep original claims and settled ballots.
Only current special trust in the inconsistent account is withdrawn.
"""
import hashlib
import re
from public_evidence import (_norm, _is_self_seer, _is_seer_retraction,
                             _extract_seer_claims)
from shared_strategy import SEATS, _settlement

# Deliberately narrow grammar: one complete leading present self-statement.
# No role guessing, role comparisons, hypothetical or reported statements.
_CIVILIAN = re.compile(r'^\s*(?:我|本人)\s*(?:是|就是|确实是)\s*(?:([1-6]号)\s*[,，:：]?\s*)?(?:一名|一个|普通)?\s*(?:普通)?(?:村民|平民)\s*[。.!！;；](?=.|$)', re.S)
_QUOTE_FRAME = re.compile(r'(?:这是|这是在|以上是|这句是|前面是|这句话是|这段是|原话是|只是|这里)(?:.{0,16})(?:引语|转述|原话|举例|引用|假设|模拟|复述)')
_MAX = 48


def direct_civilian(speaker, text):
    if speaker not in SEATS or not isinstance(text, str) or not 0 < len(text) <= 500:
        return False
    clean = _norm(text)
    m = _CIVILIAN.match(clean)
    if not m or (m[1] and m[1] != speaker):
        return False
    if _is_self_seer(clean, speaker, compact=True) or _QUOTE_FRAME.search(clean):
        return False
    return True


def capture(rows, conflicts, speaker, text, day, me, settlements, observed, vote_round, finished):
    if rows is None or conflicts is None or finished or me not in SEATS or speaker not in SEATS or speaker == me:
        return rows, conflicts
    if type(day) is not int or not 1 <= day <= 4 or not isinstance(text,str) or not 0 < len(text) <= 500:
        return rows, conflicts
    nights={d for d,status,name,msg in settlements if type(d) is int and status=='night_info'
            and _settlement(status,name,msg) is not None}
    if not nights or day != max(nights) or not set(range(1,day+1)) <= nights:
        return rows, conflicts
    if any(type(d) is int and d >= day and status=='vote_result' for d,status,_,_ in settlements):
        return rows, conflicts
    if day == 1:
        # A report first seen after a vote request/receipt cannot be backdated.
        if (type(vote_round) is int and vote_round >= day or
                any(type(v.get('round')) is int and v['round'] >= day for v in observed)):
            return rows, conflicts
        if not _is_self_seer(text,speaker,compact=True) or _is_seer_retraction(text):
            return rows, conflicts
        reports = [dict(c) for c in _extract_seer_claims(speaker,text,day,compact=True)
                   if c.get('confidence')=='explicit' and c.get('source')]
        out=list(rows)
        for c in reports:
            if c not in out:out.append(c)
        return (out,conflicts) if len(out)<=_MAX else (None,None)
    if not direct_civilian(speaker,text):return rows,conflicts
    prior=[c for c in rows if c['speaker']==speaker]
    if not prior:return rows,conflicts
    # Earliest conflict survives repeats or subsequent self-claims. As with
    # explicit retractions, re-claiming cannot restore sole-account privilege.
    if any(r['speaker']==speaker for r in conflicts):return rows,conflicts
    marker={'speaker':speaker,'round':day,'source':hashlib.sha256((f'{day}|{speaker}|'+_norm(text)).encode()).hexdigest()[:12],
            'prior_sources':sorted({c['source'] for c in prior})}
    return rows,list(conflicts)+[marker]


def effective(conflicts, day, me, finished):
    if conflicts is None or me not in SEATS or finished or type(day) is not int or day < 2:
        return []
    return [c for c in conflicts if 2<=c['round']<=day and c['speaker']!=me]


def explain(conflicts):
    if not conflicts:return ''
    return '【报验来源冲突】'+ '；'.join(f"{c['speaker']}首日明确自报预言家并报验，第{c['round']}天又直接自称平民（来源{c['source']}）" for c in conflicts)+'。撤销该来源当前唯一报验者特权；原报验、已知的直接报验矛盾及实票仍保留，不能因此确认其为狼或认证对跳者。'


def tied_account_focus(day, me, choices, rows, conflicts, retractions, claims, situation, scores):
    """Weak fallback only: a source conflict in a complete two-account tie.

    The other account need not be true. Past votes are retained as facts and
    as evidence of a previously actionable contest, not faction labels.
    Do not use a vote prefix as if it were the completed ballot.
    """
    if (day!=2 or not rows or not conflicts or situation is None or
            situation.day!=day or situation.me!=me or len(situation.alive)<3 or
            set(situation.alive)!=(set(choices)|{me}) or not situation.prior_ballots):
        return None
    from collections import Counter
    from villager.crisis import ballot_leverage
    from shared_strategy import ALL_WORLDS
    prior=dict(situation.prior_ballots)
    reports={}
    for c in rows:
        reports.setdefault(c['speaker'],set()).add((c['target'],c['verdict']))
    if len(reports)!=2 or any(len(r)!=1 for r in reports.values()):return None
    if {c['speaker'] for c in claims}-set(reports):return None
    a,b=sorted(reports)
    if prior.get(a)!=b or prior.get(b)!=a:return None
    tally=Counter(prior.values())
    if set(tally)!={a,b} or tally[a]!=tally[b]:return None
    conflicted={c['speaker'] for c in conflicts}
    if len(conflicted & {a,b})!=1:return None
    target=next(iter(conflicted & {a,b})); rival=b if target==a else a
    # A first-person identity conflict is not a check. Require the old rival
    # not to have been contradicted by itself/our own known identity. Keep
    # the rival's account conditional and do not give it sole-source power.
    if target not in choices or rival in {r['speaker'] for r in retractions}:return None
    relevant=[c for c in claims if c['speaker']==rival]
    checks=set(reports[rival])|{(c['target'],c['verdict']) for c in relevant}
    if (me,'狼人') in checks or any((t,'好人') in checks and (t,'狼人') in checks for t,_ in checks):return None
    alive=set(situation.alive)
    if not any(w[me]=='villager' and w[rival]=='seer' and
               0<2*sum(w[t]=='wolf' for t in alive)<len(alive) and
               all((w[t]=='wolf')==(v=='狼人') for t,v in checks) for w in ALL_WORLDS):return None
    # Previous actual independent support and present reachability are distinct
    # from a claim that those voters will repeat their votes.
    if not any(s in choices and s not in (target,rival) and t==target for s,t in prior.items()):return None
    if any(s!=target and x>=.7 for s,x in scores.items()):return None
    if target not in ballot_leverage(situation)[0]:return None
    return {'target':target,'rival':rival,'day':day-1,'votes':tally[target]}


def reversed_gold_focus(day, me, choices, rows, conflicts, retractions, claims, situation, scores):
    """A source attacks its own opening gold after changing role.

    Require an independently stated current vote and a rival's feasible
    account; this is a weak *conditional* comparison, not a role assignment.
    """
    if (day!=2 or not rows or not conflicts or situation is None or
            situation.day!=day or situation.me!=me or not situation.prior_ballots or
            set(situation.alive)!=(set(choices)|{me})):
        return None
    from villager.crisis import ballot_leverage
    from shared_strategy import ALL_WORLDS
    reports={}
    for c in rows:reports.setdefault(c['speaker'],set()).add((c['target'],c['verdict']))
    if len(reports)!=2 or any(len(r)!=1 for r in reports.values()) or {c['speaker'] for c in claims}-set(reports):return None
    a,b=sorted(reports)
    bad={c['speaker'] for c in conflicts}
    if len(bad & {a,b})!=1:return None
    target=next(iter(bad & {a,b})); rival=b if target==a else a
    if target not in choices or rival not in choices or rival in {r['speaker'] for r in retractions}:return None
    if reports[target]!={(rival,'好人')}:return None
    intents=dict(situation.intents)
    if intents.get(target)!=rival or intents.get(rival)!=target:return None
    support=tuple(s for s,t in situation.intents if t==target and s not in (target,rival,me))
    if not support:return None
    checks=set(reports[rival])|{(c['target'],c['verdict']) for c in claims if c['speaker']==rival and c.get('confidence')=='explicit' and c.get('source')}
    if not any(c['speaker']==rival and c['round']==day and c['target']==target and c['verdict']=='狼人' and c.get('confidence')=='explicit' and c.get('source') for c in claims):return None
    if len({t for t,_ in checks})>day or (me,'狼人') in checks or any((t,'好人') in checks and (t,'狼人') in checks for t,_ in checks):return None
    alive=set(situation.alive)
    if not any(w[me]=='villager' and w[rival]=='seer' and
               0<2*sum(w[t]=='wolf' for t in alive)<len(alive) and
               all((w[t]=='wolf')==(v=='狼人') for t,v in checks) for w in ALL_WORLDS):return None
    if any(s!=target and x>=.7 for s,x in scores.items()):return None
    if target not in ballot_leverage(situation)[0]:return None
    return {'target':target,'rival':rival,'support':support,'kind':'reversed_gold'}


def focus_speech(focus):
    t,r=focus['target'],focus['rival']
    if focus.get('kind')=='reversed_gold':
        others='、'.join(focus['support'])
        return (f'{t}首日公开报{r}为好人，今天改称平民又主张投{r}。'
                f'{r}本轮报验{t}为狼且主张投{t}，{others}也明确主张投{t}。'
                f'报验未经认证，但{t}需解释身份和原金水的前后矛盾。我今天暂投{t}。有更可靠反证会改判。')
    n,d=focus['votes'],focus['day']
    return (f'第{d}天{t}与{r}都公开报验，实际互投且各得{n}票。'
            f'{t}今天又自称平民，原报验身份前提已不一致。'
            f'不能因死亡就认证{r}，也不能继续把投{t}的票当作攻击真预的证据。'
            f'我今天暂投{t}。请先解释前后身份，有更可靠反证我会改判。')

def recanted_report_ballot_signals(rows, conflicts, ballots, choices, day, claimants=()):
    """Return capped, conditional history signals for ballots against a now-recanted report.

    This does NOT restore reporter privilege or treat the reported player as good.
    It preserves only the observable relation between an opening public report and
    an already-settled public ballot, at low weight for emergency fallback use.
    """
    if (not rows or not conflicts or type(day) is not int or day < 2
            or not isinstance(choices, (list, tuple, set))):
        return {}
    # With competing public claimants, the report history is contested and
    # must not become a ballot-ranking shortcut.
    unique_claimants = set(claimants or ())
    conflicted_speakers = {c.get("speaker") for c in conflicts if isinstance(c, dict)}
    if len(unique_claimants) != 1 or not unique_claimants <= conflicted_speakers:
        return {}
    conflict_sources = {
        (c.get("speaker"), source)
        for c in conflicts if isinstance(c, dict)
        for source in (c.get("prior_sources") or ())
    }
    if not conflict_sources:
        return {}
    reports = {
        (r.get("speaker"), r.get("target"))
        for r in rows if isinstance(r, dict)
        and (r.get("speaker"), r.get("source")) in conflict_sources
        and r.get("verdict") == "好人"
        and r.get("target") in SEATS
    }
    if not reports:
        return {}
    out = {}
    for item in ballots or ():
        try:
            ballot_day, voter, target = item
        except (TypeError, ValueError):
            continue
        if (type(ballot_day) is not int or ballot_day >= day
                or day - ballot_day > 2 or voter not in choices
                or target not in choices
                or not any(voter != speaker and target == reported
                           for speaker, reported in reports)):
            continue
        # The signal is a conditional historical association, not evidence
        # that the target was actually good or that the voter was actually wolf.
        out[voter] = max(out.get(voter, 0.0), 1.0)
    return out


def qualified_conflicts(observed, opening):
    """Policy downgrade requires independently witnessed opening accounts.

    A lone account changing its role description does not identify its
    faction or invalidate independent public behavior. Keep the observation
    for audit, but retain the established E11 soft policy in that unresolved
    case. The competing reports must have been captured before the first
    ballot; a late assertion cannot manufacture an opening opponent.
    """
    if not observed or not opening:
        return []
    reporters={r['speaker'] for r in opening}
    if len(reporters)<2:
        return []
    return [r for r in observed if r['speaker'] in reporters]
