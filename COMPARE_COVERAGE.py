"""Matched-seed coverage reference, not a comparison of competitive strength.

Run the same focus Agent, model mode, seed and calibration against ordinary
stress-v31 tactical opponents instead of coverage pressure. Score coverage
only, separately from any release gate. No candidate is consulted.
"""
import argparse,json,os,sys
from collections import Counter,defaultdict
from contextlib import ExitStack
from pathlib import Path
from arena_strategy import bench,field
from arena.game import SEATS
from arena_lab.league import CONFIG
from arena_hetero.__main__ import audit_game

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--plan',required=True);p.add_argument('--archive',required=True);p.add_argument('--base',required=True);p.add_argument('--calibration',required=True);p.add_argument('--out',required=True);p.add_argument('--target-run');a=p.parse_args()
    if os.environ.get('PYTHONHASHSEED')!='0':p.error('set PYTHONHASHSEED=0')
    plan=json.loads(Path(a.plan).read_text(encoding='utf-8'));bench.check_plan(plan)
    if any(r['kind']!='replacement' for r in plan['rows']):p.error('replacement-only plan required')
    if field.sha(a.calibration)!=plan['model_sha256']:p.error('calibration mismatch')
    out=Path(a.out);out.mkdir(parents=True,exist_ok=False)
    CONFIG.update(WEREWOLF_BAYES_MODE=plan['bayes'],WEREWOLF_CSP_MODE=plan['bayes'],WEREWOLF_RELATION_SHADOW='shadow')
    ordinary=defaultdict(Counter);rows=[]
    with ExitStack() as st,(out/'games.jsonl').open('x',encoding='utf-8') as stream:
        pool=bench.StrategyPool(st,a.archive,{'baseline':a.base},sys.executable,60)
        pool.model=json.loads(Path(a.calibration).read_text(encoding='utf-8'))
        for row in plan['rows']:
            pool.answer=row['answer'];focus=row['focus']
            g=pool.play(row['seed'],{s:'baseline' if s in focus else 'stress-v31' for s in SEATS})
            m=bench.game_metrics(g,focus);ordinary[row['scenario']].update(m['metrics'])
            rows.append(dict(seed=row['seed'],scenario=row['scenario'],focus=focus,metrics=m['metrics']))
            stream.write(json.dumps(dict(spec=row,game=g),ensure_ascii=False,separators=(',',':'))+'\n');stream.flush()
        metadata=pool.metadata()
    result=dict(kind='matched-seed-ordinary-coverage',plan_sha256=plan['plan_sha256'],calibration_sha256=plan['model_sha256'],ordinary={k:dict(v) for k,v in ordinary.items()},rows=rows,metadata=metadata,raw_games_sha256=field.sha(out/'games.jsonl'),limits='Same focus Agent/seed/model mode, different opponents; coverage comparison only, not causal competitive gain.')
    if a.target_run:
        tar=Path(a.target_run);r=json.loads((tar/'report.json').read_text(encoding='utf-8'))
        if r['plan_sha256']!=plan['plan_sha256'] or r['model_sha256']!=plan['model_sha256']:raise ValueError('target plan mismatch')
        result['targeted']={k:v['baseline_metrics'] for k,v in r['strata'].items() if k in ordinary}
    field.dump(out/'report.json',result);print(json.dumps({k:{x:v.get(x,0) for x in ('focus_vote_competing_source_conflict','focus_vote_three_alive','focus_vote_source_conflict')} for k,v in ordinary.items()}))
if __name__=='__main__':main()
