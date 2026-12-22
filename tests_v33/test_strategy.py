import copy,json,os,tempfile,unittest
from pathlib import Path
from collections import Counter
from arena_strategy import ROOT
from arena_strategy import field,bench,gate
from arena.game import SEATS,Referee,dealt_roles,Observation,Notice
from arena_lab.tactical import TacticalBot
from arena_hetero.__main__ import LocalBot,audit_game,digest

class ContractTests(unittest.TestCase):
    def test_compact_report_own(self):
        self.assertEqual(field.signals('我2号，预言家。昨晚验3号好人。','2号')[:2],('seer',(('3号','good'),)))
    def test_compact_report_wrong_seat(self):
        ro,rep,ret,intent=field.signals('我2号，预言家。昨晚验3号好人。','4号')
        self.assertFalse(('3号','good') in rep)
    def test_retraction(self):
        self.assertTrue(field.signals('我是普通村民。核对实票。','2号','seer',2)[2])
        self.assertFalse(field.signals('2号说我是普通村民。','3号','seer',2)[2])
    def test_vote_conversion(self):
        roles=dict(zip(SEATS,('villager','wolf','villager','wolf','witch','seer')))
        ballots=dict(zip(SEATS,('2号','6号','2号','6号','6号','4号')))
        m=field.ballot_metrics(roles,'1号',ballots,SEATS,'6号',True,{}, {})
        self.assertEqual((m['wolf_hits'],m['hit_not_eliminated'],m['wolf_eliminated']),(1,1,0))
    def test_dead_not_counted(self):
        roles=dealt_roles(3)
        self.assertEqual(field.ballot_metrics(roles,'1号',{},SEATS[1:],None,False,{},{}),Counter())
    def test_missing_ballot_no_counterfactual(self):
        roles=dealt_roles(4);me=next(s for s in SEATS if roles[s]=='villager')
        m=field.ballot_metrics(roles,me,{},SEATS,None,False,{},{});self.assertEqual(m['invalid_or_missing'],1);self.assertEqual(m['fixed_other_ballot_eligible'],0)
    def test_temporal_cut(self):
        self.assertEqual(field.split_name(1000,1000),'recent_observation')
        self.assertEqual(field.split_name(999,1000),'historical')
    def test_field_fixture_no_future_labels(self):
        d=ROOT/'evidence/v33/field';o=[json.loads(x) for x in (d/'observations.jsonl').read_text(encoding='utf-8').splitlines()];l=[json.loads(x) for x in (d/'labels.jsonl').read_text(encoding='utf-8').splitlines()]
        self.assertTrue(o);self.assertEqual({x['sample_id'] for x in o},{x['sample_id'] for x in l})
        for x in o:
            self.assertEqual(set(x),{'sample_id','view'});v=x['view'];self.assertEqual(v['role'],'villager');self.assertNotIn(v['seat'],v['choices'])
            self.assertEqual(set(v),{'seat','role','action','round','message','choices','notices'})
            for n in v['notices']:
                self.assertLessEqual(n['round'],v['round'])
                self.assertNotIn(n['status'],('skill_result','wolf_speech','result'))
                if n['status'] in ('vote','vote_result'):self.assertLess(n['round'],v['round'])
    def test_calibration_only_training(self):
        d=ROOT/'evidence/v33/field';m=json.loads((d/'calibration.json').read_text(encoding='utf-8'));r=json.loads((d/'report.json').read_text(encoding='utf-8'));train=[x for x in r['rooms'] if x['split']=='train']
        self.assertEqual(m['train_rooms'],[x['room'] for x in train])
        self.assertEqual(m['train_hashes'],[x['sha256'] for x in train])
        self.assertTrue(all(0<v['mean']<1 for v in m['rates'].values()))
    def test_plan_reproducibility(self):
        p=bench.make_plan(123,3,crossover=2)
        self.assertEqual(p,bench.make_plan(123,3,crossover=2));self.assertEqual(bench.check_plan(p),p['plan_sha256'])
        self.assertEqual(len(set(r['seed'] for r in p['rows'])),len(p['rows']))
        for row in p['rows']:
            if row['kind']=='replacement':
                self.assertTrue(all(dealt_roles(row['seed'])[s]=='villager' for s in row['focus']))
    def test_plan_tampering(self):
        p=bench.make_plan(123,1);p['rows'][0]['seed']+=1
        with self.assertRaises(ValueError):bench.check_plan(p)
    def test_plan_duplicate_seed_even_if_rehashed(self):
        p=bench.make_plan(123,1);p['rows'][1]['seed']=p['rows'][0]['seed'];p['plan_sha256']=digest({k:v for k,v in p.items() if k!='plan_sha256'})
        with self.assertRaises(ValueError):bench.check_plan(p)
    def test_plan_heterogeneous_profiles(self):
        p=bench.make_plan(123,6,('natural-mixed',),('empty',))
        seen={x for r in p['rows'] for x in r['assignment'].values()}
        self.assertTrue(set(bench.EXTERNAL)<=seen)
    def test_endgame_legal_wolf_bus(self):
        n=(Notice('start',1,'4号','你的队友是2号'),Notice('night',1),Notice('night_info',1,message='平安夜'),Notice('discuss',1))
        v=Observation('4号','wolf','vote',1,'1号,2号,3号,5号,6号',('1号','2号','3号','5号','6号'),n)
        b=bench.EndgamePressure('adaptive',123,'4号',{},'coalition-skeptic',contextual=True)
        self.assertEqual(b.act(v),'2号')
    def test_endgame_potions_legal(self):
        v=Observation('4号','witch','skill',1,'今晚1号被杀，解药可用，毒药可用。',('不使用','救1号','毒2号'),(Notice('start',1,'4号'),))
        b=bench.EndgamePressure('adaptive',123,'4号',{},'coalition-skeptic',contextual=True)
        self.assertEqual(b.act(v),'不使用')
    def test_coalition_verified_check(self):
        n=(Notice('start',1,'4号'),Notice('skill_result',1,'2号','2号是狼人'),Notice('night_info',1,message='平安夜'),Notice('discuss',1,'3号','我今天投1号。'))
        v=Observation('4号','seer','vote',1,'1号,2号,3号,5号,6号',('1号','2号','3号','5号','6号'),n)
        b=bench.CoalitionBot('adaptive',1,'4号',{},'coalition-follow')
        self.assertEqual(b.act(v),'2号')
    def test_significance(self):
        self.assertEqual(gate.sign_p(0,0),1)
        self.assertAlmostEqual(gate.sign_p(5,0),1/32)
        self.assertGreater(gate.sign_p(4,0),.05)
    def test_paired_identical_game(self):
        seed=123;players={s:LocalBot(TacticalBot('adaptive',seed,s,{},contextual=True)) for s in SEATS}
        g=Referee(seed,players,True).run();g['assignment']={s:'local' for s in SEATS};g['traces']={s:q.trace for s,q in players.items()};g['finish']={s:q.finish for s,q in players.items()}
        self.assertEqual(audit_game(g),sum(g['actions'].values()))
        focus=[next(s for s in SEATS if g['roles'][s]=='villager')]
        r=bench.compare_pair(dict(seed=seed,scenario='local',answer='empty',focus=focus,A=g,B=copy.deepcopy(g)))
        self.assertFalse(r['old_win_to_loss']);self.assertFalse(r['enemy_to_non_enemy']);self.assertFalse(r['new_invalid_seats'])
    def test_malformed_field_archive(self):
        import zipfile
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'a.zip'
            with zipfile.ZipFile(p,'w') as z:
                z.writestr('a.json',json.dumps({'room':{'roomId':1,'gameType':'spy'}}));z.writestr('b.json',json.dumps({'room':{'roomId':1,'gameType':'different'}}))
            with self.assertRaises(ValueError):field.run_field(p,Path(td)/'out')
if __name__=='__main__':unittest.main()
