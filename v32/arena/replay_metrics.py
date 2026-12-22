"""Post-game evaluation ONLY. True roles must never be policy inputs."""
import re
from .strong_bots import analyze
from .game import SEATS


def summarize(result):
    roles=result['roles']; alive=set(SEATS); plans={}; latest_seer={}
    rows={s:dict(votes=0,good_votes=0,wolf_hits=0,key_good_votes=0,key_wolf_hits=0,
                 comparable_plans=0,aligned_plans=0,public_leak_alerts=0,
                 true_seer_calls=0,true_seer_call_votes=0,true_seer_call_opportunities=0) for s in SEATS}
    for e in result.get('events') or ():
        day=e.get('round')
        if e.get('event')=='notice' and e.get('status') in ('night_info','vote_result'):
            if '出局' in (e.get('message') or ''): alive.difference_update(re.findall(r'[1-6]号',e['message']))
        elif e.get('event')=='action' and e.get('valid'):
            s=e['seat']; t=e['result']; row=rows[s]
            if e['phase']=='discuss' and s in alive:
                signal=analyze(t,round_no=day); plans[day,s]=signal.vote
                row['public_leak_alerts']+=int(signal.leak)
                if roles[s]=='seer' and signal.role=='seer' and signal.vote:
                    latest_seer[day]=signal.vote; row['true_seer_calls']+=1
            elif e['phase']=='vote':
                row['votes']+=1
                if roles[s]!='wolf':
                    row['good_votes']+=1; row['wolf_hits']+=int(roles[t]=='wolf')
                    if len(alive)<=4:
                        row['key_good_votes']+=1; row['key_wolf_hits']+=int(roles[t]=='wolf')
                if plans.get((day,s)):
                    row['comparable_plans']+=1; row['aligned_plans']+=int(t==plans[day,s])
                if roles[s]!='wolf' and roles[s]!='seer' and day in latest_seer:
                    row['true_seer_call_opportunities']+=1
                    row['true_seer_call_votes']+=int(t==latest_seer[day])
    return rows
