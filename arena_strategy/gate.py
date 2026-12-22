"""Independent report recomputation and conservative strategic release screen."""
import json,math
from pathlib import Path
from collections import defaultdict
from .field import sha
from .bench import check_plan,compare_pair,score,VERSION
from arena.game import SEATS,dealt_roles
from arena_hetero.__main__ import audit_game

def sign_p(gains,losses):
    n=gains+losses
    if not n:return 1.0
    # Exact one-sided paired sign test; no dependence across repeated seeds.
    return sum(math.comb(n,k) for k in range(gains,n+1))/(2**n)

def audit(directory,min_pairs=144,min_coverage=5,alpha=.05):
    if min_pairs<1 or min_coverage<1 or not 0<alpha<1:raise ValueError('invalid threshold')
    d=Path(directory);plan=json.loads((d/'plan.json').read_text(encoding='utf-8'));report=json.loads((d/'report.json').read_text(encoding='utf-8'))
    h=check_plan(plan)
    if h!=report['plan_sha256'] or sha(d/'games.jsonl')!=report['raw_games_sha256']:raise ValueError('raw evidence mismatch')
    rows=[json.loads(l) for l in (d/'games.jsonl').read_text(encoding='utf-8').splitlines()]
    if len(rows)!=len(plan['rows']):raise ValueError('incomplete plan')
    pairs=[];cross=[];strata=defaultdict(list)
    for spec,r in zip(plan['rows'],rows):
        if any(r.get(k)!=v for k,v in spec.items()):raise ValueError('row plan mismatch')
        for arm,g in [('B',r['B']),('A',r['A'])]:
            if g['seed']!=spec['seed'] or g['roles']!=dealt_roles(g['seed']):raise ValueError('seed/roles mismatch')
            if spec['kind']=='replacement':
                label='baseline' if arm=='B' else 'candidate';expected={s:label if x=='focus' else x for s,x in spec['assignment'].items()}
            else:
                good='baseline' if arm=='B' else 'candidate';bad='candidate' if good=='baseline' else 'baseline';expected={s:bad if g['roles'][s]=='wolf' else good for s in SEATS}
            if g['assignment']!=expected:raise ValueError('opponent changed')
            audit_game(g)
        if spec['kind']=='replacement':
            p=compare_pair(r);pairs.append(p);strata[p['scenario']].append(p);strata['answer:'+p['answer']].append(p)
        else:
            b,a=r['B'],r['A'];ow=b['winner']=='good';nw=a['winner']=='good'
            cross.append(dict(seed=spec['seed'],answer=spec['answer'],baseline_good_win=ow,candidate_good_win=nw,old_good_win_to_loss=ow and not nw,old_good_loss_to_win=not ow and nw,invalid_old=sum(b['invalid'].values()),invalid_new=sum(a['invalid'].values())))
    summary=score(pairs);by={k:score(v) for k,v in strata.items()}
    if summary!=report['summary'] or pairs!=report['pairs'] or by!=report['strata'] or cross!=report['crossover']:raise ValueError('reported result differs from raw evidence')
    c=summary['counts'];coverage=summary['baseline_metrics'];block=[]
    for key in ('old_win_to_loss','enemy_to_non_enemy','new_invalid_same_input','pairs_with_new_invalid'):
        if c.get(key,0):block.append(key)
    if c.get('pairs',0)<min_pairs:block.append('insufficient_pair_count')
    if any(x['old_good_win_to_loss'] or x['invalid_new']>x['invalid_old'] for x in cross):block.append('crossover_regression')
    if not cross:block.append('no_direct_crossover')
    for k in ('focus_vote_dual_claim','focus_vote_source_conflict','focus_vote_competing_source_conflict','focus_vote_three_alive','focus_vote_cross_round'):
        if coverage.get(k,0)<min_coverage or summary['candidate_metrics'].get(k,0)<min_coverage:block.append('coverage:'+k)
    for answer in ('timely','empty','timeout'):
        if 'answer:'+answer not in by:block.append('missing_answer:'+answer)
    p=sign_p(c.get('old_loss_to_win',0),c.get('old_win_to_loss',0))
    if p>alpha or not c.get('old_loss_to_win',0):block.append('insufficient_paired_gain')
    return dict(status='STRATEGIC_SCREEN_PASS_NOT_RELEASE' if not block else 'NO_GO_OR_INSUFFICIENT',blockers=block,summary=summary,sign_test_one_sided=p,thresholds=dict(min_pairs=min_pairs,min_coverage=min_coverage,alpha=alpha),crossover=cross,limits='Statistical screen only. Separate historical regressions, internal-trigger coverage for the actual changed policy, resource/privacy and production packaging required. No live win-rate claim. User must predeclare thresholds and holdout seeds.')
