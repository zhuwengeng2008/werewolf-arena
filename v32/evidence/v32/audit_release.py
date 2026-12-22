import json,hashlib,sys,os
from pathlib import Path
from collections import Counter,defaultdict
from arena_hetero.__main__ import audit_game,stable,profile_metrics,lab_hash
from arena_hetero.dataset import games
from arena_hetero.external_sources import file_sha
root=Path(__file__).resolve().parents[2];r=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else root/'evidence/v32/final';freeze=json.loads((root/'evidence/v32/freeze.json').read_text());plan=json.loads((root/'evidence/v32/plan.json').read_text());assert lab_hash()==freeze['lab_sha256'];assert all(file_sha(root/p)==h for p,h in freeze['files'].items());counts=Counter();summary={};allgames=[];perprof=defaultdict(Counter)
for f in sorted(r.glob('*.rc')):assert f.read_text().strip()=='0',str(f)
for f in sorted(r.glob('*.json')):
 d=json.loads(f.read_text());name=f.stem
 if name.startswith(('legacy-','compat-')):assert d['summary']['pairs']==d['summary']['equal'];counts['legacy']+=d['summary']['equal'];continue
 assert d['metadata']['lab_sha256']==freeze['lab_sha256'] and d['metadata']['archive_sha256']=='031a587f2bdadb5e99878b3f9c18f2c7f16d03d865d72f0ea730df4506bd50cb'
 for p,workers in d['metadata']['runtime'].items():
  for w in workers:assert w['ok'] and not w.get('blocks') and not w.get('source_errors'),(name,p,w)
 if name in ('branch','cli-fork'):
  rows=d['rows'] if name=='branch' else [d];assert name!='branch' or not d['no_vote']
  for row in rows:
   a,b=row['original'],row['candidate'];audit_game(a);audit_game(b,(row['ordinal'],row['alternate']));assert not a['invalid'] and not b['invalid'];allgames.extend([a,b]);counts['branch']+=1;counts['branch_win_change']+=a['winner']!=b['winner']
 else:
  gg=list(games(d));assert all(not g['invalid'] for g in gg);assert all(audit_game(g)>0 for g in gg);allgames.extend(gg)
  if d['kind']=='heterogeneous-paired':assert all(stable(x['A'])==stable(x['B']) for x in d['rows']);counts['self_pairs']+=len(d['rows'])
  if d['kind']=='heterogeneous-crossover':
   assert all(p[0]['roles']==p[1]['roles'] and p[0]['seed']==p[1]['seed'] for p in d['rows']);assert sum(g['a_win'] for g in gg)==d['summary']['a_wins'];assert profile_metrics(gg)==d['profile_metrics'];counts['duel_games']+=len(gg)
  if name=='mix':assert profile_metrics(gg)==d['profile_metrics'];counts['mixed_games']=len(gg)
 summary[name]={'summary':d.get('summary'), 'a_good_wins':d.get('a_good_wins'), 'a_wolf_wins':d.get('a_wolf_wins'),'sha256':file_sha(f)}
for g in allgames:
 counts['games']+=1;counts['games_r181']+=('r181' in g['assignment'].values());counts['notices']+=sum(e['event']=='notice' for e in g['events']);counts['private_notices']+=sum(e['event']=='notice' and e['status'] in ('start','wolf_speech','skill_result') for e in g['events']);counts['private_deliveries']+=sum(len(e['recipients']) for e in g['events'] if e['event']=='notice' and e['status'] in ('start','wolf_speech','skill_result'));counts['actions']+=sum(len(ts) for ts in g['traces'].values());counts['invalid']+=sum(g['invalid'].values());counts['r181_actions']+=sum(len(g['traces'][s]) for s,v in g['assignment'].items() if v=='r181')
 for s,ts in g['traces'].items():
  p=g['assignment'][s];perprof[p]['roles:'+g['roles'][s]]+=1
  for t in ts:
   counts['model_substitutes']+=len(t['probes']);counts['protocol_normalizations']+=t['raw']!=t['result'];counts['math_decisions']+=t.get('decision_calls',0);counts['timeouts']+=len(t['timeouts']);perprof[p]['actions']+=1;perprof[p]['probes']+=len(t['probes']);perprof[p]['normalized']+=t['raw']!=t['result'];perprof[p]['math']+=t.get('decision_calls',0)
md=json.loads((r/'dataset/manifest.json').read_text());assert md['source_sha256']==file_sha(r/'mix.json');assert all(file_sha(r/'dataset'/n)==h for n,h in md['files'].items());obs=[json.loads(l) for l in (r/'dataset/observations.jsonl').open()];labels=[json.loads(l) for l in (r/'dataset/labels.jsonl').open()];assert len(obs)==len(labels)==sum(md['counts'].values())==sum(sum(len(ts) for ts in g['traces'].values()) for g in json.loads((r/'mix.json').read_text())['rows']);assert len(set(o['sample_id'] for o in obs))==len(obs);groups={};cc=Counter();
for o,l in zip(obs,labels):
 assert set(o)=={'sample_id','view'} and o['sample_id']==l['sample_id'] and set(o['view'])=={'seat','role','action','round','message','choices','notices'};groups.setdefault(l['group_id'],l['split']);assert groups[l['group_id']]==l['split'];cc[l['split']]+=1
assert dict(cc)==md['counts'];assert dict(Counter(groups.values()))==md['seed_groups'];counts['dataset_actions']=len(obs)
assert counts['games']==818 and counts['duel_games']==560 and counts['legacy']==3200 and counts['self_pairs']==44 and counts['branch']==25 and counts['mixed_games']==120 and not counts['invalid']
output={'lab_sha256':freeze['lab_sha256'],'counts':dict(counts),'profiles':{p:dict(c) for p,c in perprof.items()},'results':summary,'dataset_counts':md['counts'],'dataset_groups':md['seed_groups']};assert json.loads((r/'audit_summary.txt').read_text())==output,'summary mismatch';print(json.dumps(output['counts'],indent=2));print('dataset groups',md['seed_groups']);print('profiles',output['profiles'])
