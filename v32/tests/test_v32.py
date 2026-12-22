"""Facility tests; require the exact reviewed source archive, no skips."""
import copy
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from arena.game import SEATS
from arena_hetero.__main__ import Pool,mix_assignment,audit_game,stable,fork,paired,profile_metrics,ExternalWorker
from arena_hetero.external_sources import prepare,verify,PROFILES
from arena_hetero.external_worker import normalize
from arena_hetero.dataset import export

class ExternalLab(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stack=ExitStack();cls.addClassCleanup(cls.stack.close)
        cls.archive=Path(os.environ['ARENA_EXTERNAL_ARCHIVE'])
        cls.pool=Pool(cls.stack,cls.archive,{},sys.executable,30)
        cls.labels=['001','003','003-v25','004','l4-v31','stress-v31']
        cls.rows=[cls.pool.play(seed,dict(zip(SEATS,cls.labels[shift:]+cls.labels[:shift]))) for seed in range(1120400,1120404) for shift in range(6)]
        if any(r['invalid'] for r in cls.rows):raise AssertionError('invalid smoke actions')
    def test_all_roles_and_profiles(self):
        for label in self.labels:
            roles={r['roles'][s] for r in self.rows for s in SEATS if r['assignment'][s]==label}
            self.assertEqual(roles,{'villager','wolf','seer','witch'},label)
        m=profile_metrics(self.rows)
        self.assertGreater(m['003-v25']['math_decisions'],0)
        self.assertEqual(m['003']['math_decisions'],0)
        self.assertGreater(m['004']['model_substitutes'],0)
    def test_exact_source_and_no_pickle(self):
        for profile in PROFILES:
            root=self.pool.source/profile.split('-')[0]
            self.assertEqual(verify(root,profile),self.pool.profiles[profile])
            self.assertFalse(list(root.rglob('*.pkl')))
            self.assertFalse(list(root.rglob('.git')))
        self.assertEqual(len(self.pool.profiles),4)
    def test_reject_modified_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'wrong.zip';p.write_bytes(b'not approved');dest=Path(tmp)/'output'
            with self.assertRaises(ValueError):prepare(p,dest)
            self.assertFalse(dest.exists())
    def test_tamper_source_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'files';prepare(self.archive,root)
            p=root/'003/agent/game.py';p.write_bytes(p.read_bytes()+b'\n# change\n')
            with self.assertRaises(ValueError):verify(root/'003','003')
    def test_normalization_never_changes_target(self):
        for s in SEATS:
            for a in ('救','毒'):
                for x in (a+s,a+s[0],a+'【'+s+'】',a+'['+s+']'):
                    self.assertEqual(normalize(x,'witch','skill'),a+s)
                self.assertEqual(normalize(a+'【'+s+']','witch','skill'),a+'【'+s+']')
        for x in ('救7','毒9号','救1号或毒2号','救1号毒2号','毒【2号】；救3号'):
            self.assertEqual(normalize(x,'witch','skill'),x)
        self.assertEqual(normalize('不用药','witch','skill'),'不使用')
        self.assertEqual(normalize('救1','seer','skill'),'救1')
    def test_reproducible_reused_workers(self):
        for r in self.rows[:3]:self.assertEqual(stable(self.pool.play(r['seed'],r['assignment'])),stable(r))
    def test_mixed_fork_actual_state(self):
        r=self.rows[0];actions=[e for e in r['events'] if e['event']=='action'];idx=next(i for i,a in enumerate(actions) if a['phase']=='vote');a=actions[idx]
        alt=next(s for s in a['choices'] if s!=a['result']);d=fork(self.pool,r,idx,alt)
        self.assertEqual(stable(d['original']),stable(r));self.assertFalse(d['candidate']['invalid'])
        self.assertEqual(d['alternate'],alt)
    def test_private_and_future_mutation_rejected(self):
        r=copy.deepcopy(self.rows[0]);n=next(e for e in r['events'] if e['event']=='notice' and e['status']=='skill_result')
        n['recipients']=list(SEATS)
        with self.assertRaises(RuntimeError):audit_game(r)
        r=copy.deepcopy(self.rows[0]);n=next(e for e in r['events'] if e['event']=='notice' and e['status']=='vote')
        r['events'].remove(n);i=next(i for i,e in enumerate(r['events']) if e['event']=='action' and e['phase']=='vote');r['events'].insert(i,n)
        with self.assertRaises(RuntimeError):audit_game(r)
    def test_wrong_view_and_missing_delivery_rejected(self):
        r=copy.deepcopy(self.rows[0]);s=next(s for s in SEATS if r['traces'][s]);r['traces'][s][0]['input_sha256']='0'*64
        with self.assertRaises(RuntimeError):audit_game(r)
        r=copy.deepcopy(self.rows[0]);r['finish'][s]['delivered']-=1
        with self.assertRaises(RuntimeError):audit_game(r)
    def test_worker_reject_wrong_role_and_future_init(self):
        with ExternalWorker(self.pool.source/'003','003',sys.executable,10) as w:
            w.request(dict(op='init',seed=123,seat='1号',role='villager',mode='empty'))
            with self.assertRaises(RuntimeError):w.request(dict(op='init',seed=123,seat='2号',role='villager',mode='empty'))
        with ExternalWorker(self.pool.source/'003','003',sys.executable,10) as w:
            w.request(dict(op='init',seed=123,seat='1号',role='villager',mode='empty'))
            with self.assertRaises(RuntimeError):w.request(dict(op='act',seat='1号',role='villager',action='vote',round=1,message='2号',choices=['2号'],notices=[dict(status='start',round=1,name='1号',message=None),dict(status='wolf_speech',round=1,name='2号',message='private')]))
    def test_dataset_exact_input_no_labels(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'r.json';r=self.rows[0];p.write_text(json.dumps(dict(kind='heterogeneous-mix',rows=[r],metadata=self.pool.metadata()),ensure_ascii=False),encoding='utf-8')
            out=Path(tmp)/'dataset';summary=export(p,out)
            xs=[json.loads(l) for l in (out/'observations.jsonl').read_text(encoding='utf-8').splitlines()];ys=[json.loads(l) for l in (out/'labels.jsonl').read_text(encoding='utf-8').splitlines()]
            self.assertEqual(len(xs),len(ys));self.assertEqual(len({y['split'] for y in ys}),1)
            self.assertEqual([x['sample_id'] for x in xs],[y['sample_id'] for y in ys])
            for x,y in zip(xs,ys):
                self.assertEqual(set(x),{'sample_id','view'});self.assertEqual(set(x['view']),{'seat','role','action','round','message','choices','notices'});self.assertEqual(x['view']['role'],y['hidden_roles'][x['view']['seat']])
            self.assertEqual(sum(summary['counts'].values()),len(xs))
    def test_paired_same_seed_same_lineup(self):
        r=paired(self.pool,'003-v25','003-v25',self.labels,[1120450],group='rotate')
        self.assertEqual(r['summary']['pairs'],6);self.assertEqual(r['summary']['old_win_to_loss'],0);self.assertEqual(r['summary']['old_loss_to_win'],0)
        for p in r['rows']:self.assertEqual(stable(p['A']),stable(p['B']))

if __name__=='__main__':unittest.main()
