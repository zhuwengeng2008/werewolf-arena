"""Fixed public-prefix replay through real SDK/ASGI; no hidden labels in worker."""
import json,os,sys
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
from arena.game import SEATS
from arena_lab.league import Worker,CONFIG
from arena_hetero.__main__ import trusted_fingerprint,digest
from .field import dump,sha
from .bench import file_fingerprint

def replay(dataset,baseline,candidate,out,*,recent_only=False,answer='empty',python=sys.executable,bayes='on'):
    if os.environ.get('PYTHONHASHSEED')!='0':raise ValueError('set PYTHONHASHSEED=0')
    if answer not in ('empty','timely','timeout') or bayes not in ('on','off'):raise ValueError('invalid settings')
    dataset=Path(dataset);out=Path(out);out.mkdir(parents=True,exist_ok=False)
    obs_path=dataset/'observations.jsonl';label_path=dataset/'labels.jsonl'
    obs=[json.loads(l) for l in obs_path.read_text(encoding='utf-8').splitlines()]
    labels=[json.loads(l) for l in label_path.read_text(encoding='utf-8').splitlines()]
    by={l['sample_id']:l for l in labels}
    if len(by)!=len(labels) or len(obs)!=len(labels) or {x['sample_id'] for x in obs}!=set(by):raise ValueError('observation/label join mismatch')
    roots={'B':baseline,'A':candidate};frozen={k:trusted_fingerprint(v) for k,v in roots.items()}
    CONFIG.update(WEREWOLF_BAYES_MODE=bayes,WEREWOLF_CSP_MODE=bayes,WEREWOLF_RELATION_SHADOW='shadow')
    rows=[];counts=Counter();cfg=json.loads((Path(__file__).resolve().parents[1]/'v32/config/field_model.json').read_text(encoding='utf-8'))
    with ExitStack() as st:
        workers={k:st.enter_context(Worker(v,python,60)) for k,v in roots.items()}
        runtime={k:w.hello for k,w in workers.items()}
        for item in obs:
            l=by[item['sample_id']]
            if recent_only and l['split']!='recent_observation':continue
            view=item['view']
            if set(item)!= {'sample_id','view'} or set(view)!= {'seat','role','action','round','message','choices','notices'} or view['role']!='villager' or view['action']!='vote':raise ValueError('invalid public view')
            if view['seat'] not in SEATS or view['seat'] in view['choices'] or set(view['choices'])-set(SEATS) or not view['choices']:raise ValueError('invalid choices')
            if view['message']!=','.join(view['choices']):raise ValueError('invalid action message')
            for i,n in enumerate(view['notices']):
                if set(n)!= {'status','round','name','message'} or n['status'] not in ('start','night','night_info','discuss','vote','vote_result'):raise ValueError('nonpublic notice')
                if n['round']>view['round'] or (n['status'] in ('vote','vote_result') and n['round']>=view['round']):raise ValueError('future or current sealed ballot')
                if n['status']=='start' and (i!=0 or n['name']!=view['seat'] or n['message'] is not None):raise ValueError('nonpublic start')
            if not view['notices'] or view['notices'][0]['status']!='start':raise ValueError('missing start')
            # Derive RNG seed from public view only. Never send room metadata,
            # sample_id, labels, actual target, or outcome into workers.
            seed=int(digest(view)[:8],16)
            r=dict(sample_id=item['sample_id'],room=l['room'],split=l['split'],day=view['round'],seat=view['seat'],input_sha256=digest(view),actual_vote=l['actual_vote'])
            for key,w in workers.items():
                w.request(dict(op='init',seed=seed,seat=view['seat'],role='villager',mode=answer,model=cfg))
                reply=w.request(dict(op='act',**view))
                if reply['delivered']!=len(view['notices']):raise RuntimeError('incomplete delivery')
                t=reply['result'];valid=t in view['choices']
                r[key]=dict(vote=t,valid=valid,wolf_hit=bool(valid and l['roles'][t]=='wolf'),probes=len(reply['probes']),timeouts=len(reply['timeouts']))
            counts['samples']+=1;counts['actual_wolf_hits']+=int(l['roles'][l['actual_vote']]=='wolf')
            counts['baseline_wolf_hits']+=int(r['B']['wolf_hit']);counts['candidate_wolf_hits']+=int(r['A']['wolf_hit'])
            counts['new_invalid']+=int(r['B']['valid'] and not r['A']['valid'])
            counts['wolf_to_good_or_invalid']+=int(r['B']['wolf_hit'] and not r['A']['wolf_hit'])
            counts['good_or_invalid_to_wolf']+=int(not r['B']['wolf_hit'] and r['A']['wolf_hit'])
            rows.append(r)
    if {k:trusted_fingerprint(v) for k,v in roots.items()}!=frozen:raise RuntimeError('source changed')
    report=dict(kind='public-prefix-replay-v33',counts=dict(counts),rows=rows,source=frozen,answer=answer,bayes=bayes,runtime=runtime,observations_sha256=sha(obs_path),labels_sha256=sha(label_path),strategy_sha256=file_fingerprint(),limits='fresh init per public vote prefix; reconstructed public observations, not exact original model/SDK history; no causal win estimate')
    dump(out/'report.json',report);return report
