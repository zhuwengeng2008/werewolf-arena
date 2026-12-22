"""Arena Lab regression. Standard library, no vendor/model dependency."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from arena.game import SEATS,ROLES,Notice,Observation,Referee
from arena.modes import source_digest
from arena_lab.signals import parse
from arena_lab.tactical import TacticalBot,Evidence,beliefs,lineup,worlds
from arena_lab.corpus import normalize,fit,prefixes,load_rooms,report
from arena_lab.branch import fork,ReplayError
from arena_lab.league import fingerprint,summarize
from arena_lab.snapshot import export
from arena_lab.__main__ import model

class TestSignals(unittest.TestCase):
    def test_real_patterns_and_attribution(self):
        self.assertEqual(parse('6号发言：我是预言家，昨晚查验5号，结果是狼人。',seat='6号').reports,(('5号','wolf'),))
        self.assertEqual(parse('我是3号预言家，昨夜查验2号是狼人。6号对跳预言家并查杀5号。',seat='3号').reports,(('2号','wolf'),))
        self.assertEqual(parse('我是预言家。我查验过4号是好人、2号是狼人。').reports,(('4号','good'),('2号','wolf')))
        s=parse('昨晚1号中刀，我用解药救了他，1号是我银水。3号却归票1号。没人跳预言家，我先带：全票出3号，若平票明天继续出3号。')
        self.assertEqual((s.role,s.saved,s.intent),('witch','1号','3号'))
        for text in ('3号公开主张投1号，我会重点核对。','如果3号是狼，我今天投3号。','我不建议投3号。','我今天投3号或4号。','我今天投3号。我今天投4号。'):
            with self.subTest(text=text):self.assertEqual(parse(text).intent,'')
        for text in ('他声称查验2号是狼人。','若我验2号是狼人就报。','我没有验2号是狼人。','“查验2号是狼人”。'):
            with self.subTest(text=text):self.assertEqual(parse(text,'seer').reports,())
        self.assertEqual(parse('6号发言：我是预言家。',seat='1号').role,'')
        self.assertTrue(parse('我退水。','seer').retract)

    def test_stance_and_goldwater_cues_are_weak_and_attributed_safe(self):
        signal=parse('我站边3号，3号是我的金水；我不信4号，今天归票5号。',seat='1号',contextual=True)
        self.assertEqual(signal.supports,('3号',))
        self.assertEqual(signal.challenges,('4号',))
        self.assertEqual(signal.anchors,('3号',))
        self.assertEqual(signal.intent,'5号')
        quoted=parse('2号说“我站边3号”。我今天投4号。',seat='1号',contextual=True)
        self.assertEqual(quoted.supports,())

    def test_public_coalition_tracks_new_evidence_without_truth_labels(self):
        notices=(
            Notice('discuss',1,'2号','我站边3号，今天投5号。'),
            Notice('discuss',1,'3号','我是预言家，查验5号是狼人。'),
            Notice('discuss',1,'4号','我不信3号，今天投2号。'),
        )
        v=Observation('1号','villager','vote',1,None,tuple(s for s in SEATS if s!='1号'),
                      (Notice('start',1,'1号'),)+notices)
        evidence=Evidence(v,contextual=True)
        self.assertIn('3号',evidence.supports['2号'])
        self.assertIn('3号',evidence.challenges['4号'])
        self.assertGreater(evidence.coalition('5号',{'1号':.2,'2号':.2,'3号':.5,'4号':.3},'1号'),0)

class TestTactical(unittest.TestCase):
    def make(self,seat,role,action='discuss',notices=(),choices=None):
        opts=choices if choices is not None else tuple(s for s in SEATS if s!=seat)
        return Observation(seat,role,action,1,None,opts,(Notice('start',1,seat),*notices))
    def test_every_seat_true_checks_and_protection(self):
        for i,seat in enumerate(SEATS):
            gold,attacker=SEATS[(i+1)%6],SEATS[(i+2)%6]
            v=self.make(seat,'seer',notices=(Notice('skill_result',1,gold,gold+'是好人'),Notice('discuss',1,attacker,'我今天投'+gold+'。')))
            bot=TacticalBot('guardian',55,seat)
            s=parse(bot.act(v),seat=seat);self.assertEqual(s.role,'seer');self.assertEqual(s.reports,((gold,'good'),))
            self.assertNotEqual(bot.act(replace(v,action='vote')),gold)
            v=self.make(seat,'seer',notices=(Notice('skill_result',1,attacker,attacker+'是狼人'),))
            self.assertEqual(bot.act(replace(v,action='vote')),attacker)
            v=self.make(seat,'witch',notices=(Notice('skill_result',1,message='女巫救了'+gold),Notice('discuss',1,attacker,'我今天投'+gold+'。')))
            s=parse(bot.act(v),seat=seat);self.assertEqual((s.role,s.saved),('witch',gold))
    def test_counterclaim_both_roles_and_wolf_private_boundary(self):
        for i,seat in enumerate(SEATS):
            other=SEATS[(i+1)%6];mate=SEATS[(i+2)%6];target=SEATS[(i+3)%6]
            speech=Notice('discuss',1,other,'我是预言家。查验'+seat+'是狼人。我今天投'+seat+'。')
            v=self.make(seat,'wolf',notices=(Notice('start',1,seat,'你的队友是'+mate),speech))
            # In this constructed view use one authoritative start event.
            v=replace(v,notices=v.notices[1:]);bot=TacticalBot('counter',1,seat)
            text=bot.act(v);self.assertEqual(parse(text,seat=seat).role,'seer');self.assertIn((other,'wolf'),parse(text,seat=seat).reports)
            self.assertNotIn('队友',text)
            w=replace(v,action='skill',choices=SEATS,notices=(v.notices[0],Notice('wolf_speech',1,mate,'今晚刀'+target+'。')))
            self.assertEqual(bot.act(w),target)
            self.assertEqual(TacticalBot('counter',1,seat).act(replace(w,action='wolf_speech')),'今晚刀'+target+'。')
            good=self.make(seat,'seer',notices=(Notice('skill_result',1,other,other+'是狼人'),speech))
            self.assertEqual(parse(bot.act(good),seat=seat).reports,((other,'wolf'),))
    def test_future_and_current_ballot_not_evidence(self):
        v=self.make('1号','villager','vote',notices=(Notice('discuss',1,'2号','我今天投3号。'),))
        more=replace(v,notices=v.notices+(Notice('discuss',2,'4号','我是预言家。查验1号是狼人。'),Notice('vote',1,'3号','4号'),Notice('skill_result',1,'4号','4号是狼人'),Notice('discuss',1,'2号','我今天投3号。')))
        bot=TacticalBot('adaptive',15,'1号');self.assertEqual(bot.act(v),bot.act(more));self.assertFalse(Evidence(more).checks);self.assertFalse(Evidence(more).prior)
        self.assertEqual(len(worlds()),180);self.assertEqual(len(beliefs(v,Evidence(v),'adaptive')),60)
    def test_deterministic_and_no_invalid(self):
        for mode in ('l4','stress','l4-v31','stress-v31'):
            for seed in range(17,23):
                def run():return Referee(seed,{s:TacticalBot(st,seed,s,contextual=mode.endswith('-v31')) for s,st in lineup(seed,mode).items()},True).run()
                a=run();self.assertEqual(a,run());self.assertFalse(a['invalid'])

    def test_contextual_mode_reacts_to_public_stance_and_changes_votes(self):
        n=(
            Notice('discuss',1,'2号','我站边3号，今天投5号。'),
            Notice('discuss',1,'3号','我是预言家，查验5号是狼人。'),
            Notice('discuss',1,'4号','我不信3号，今天投2号。'),
        )
        v=self.make('1号','villager',notices=n)
        bot=TacticalBot('guardian',42,'1号',contextual=True)
        speech=bot.act(v)
        self.assertEqual(parse(speech,seat='1号',contextual=True).intent,'5号')
        e=Evidence(v,contextual=True)
        self.assertIn('3号',e.supports['2号'])
        self.assertIn('3号',e.challenges['4号'])
    def test_conditional_branch_and_corrupted_prefix(self):
        for seed in (311,312,313,314):
            r=Referee(seed,{s:TacticalBot(st,seed,s) for s,st in lineup(seed,'l4').items()},True).run()
            actions=[e for e in r['events'] if e['event']=='action'];idx=next(i for i,a in enumerate(actions) if a['phase']=='vote');a=actions[idx];target=next(t for t in a['choices'] if t!=a['result'])
            branched=fork(r,idx,target);self.assertEqual(branched['baseline'],r);self.assertFalse(branched['candidate']['invalid'])
            self.assertEqual(branched,fork(r,idx,target))
            with self.assertRaises(ReplayError):fork(r,idx,a['seat'])
            corrupt=copy.deepcopy(r);corrupt['events'][0]['message']='tampered'
            with self.assertRaises(ReplayError):fork(corrupt,idx,target)
    def test_old_source_unchanged(self):
        self.assertEqual(source_digest(),'dfb8229793242a22a85c9f80b838209e1a8b73db10b4700abe359008d58b7473')


def raw_room(roomid=1):
    roles=dict(zip(SEATS,ROLES));alive=set(SEATS);events=[]
    def event(typ,**kw):events.append(dict(index=len(events),round=1,eventType=typ,playerList=[{'mockName':s,'playerStatus':'alive' if s in alive else 'out','role':roles[s]} for s in SEATS],**kw))
    event('nightBegin');alive.remove('3号');event('nightResult',text='昨晚3号出局');event('discussBegin')
    for s in sorted(alive):event('agentSpeech',mockName=s,text='我今天投1号。' if s!='1号' else '我今天投4号。')
    event('voteBegin')
    for s in sorted(alive):event('vote',mockName=s,voteIsValid=True,voteToMockName='4号' if s!='4号' else '1号')
    alive.remove('4号');event('voteResult',text='4号被投票出局');event('gameResult',text='狼人阵营获胜，游戏结束')
    players=[dict(mockName=s,role=roles[s]) for s in SEATS]
    return dict(myAgent=players[3],otherAgents=[p for i,p in enumerate(players) if i!=3],publicEvents=events,room={'roomId':roomid},result={'gameResult':'lost','score':-2})

class TestCorpus(unittest.TestCase):
    def test_sealed_prefix_no_truth_or_future(self):
        d=raw_room();room=normalize(d);views=list(prefixes(room));self.assertEqual(len(views),5)
        for v in views:
            self.assertEqual(v.role,'villager');self.assertFalse(any(n.status in ('vote','vote_result','result','skill_result','wolf_speech') for n in v.notices));self.assertEqual(v.notices[0].name,v.seat)
        other=copy.deepcopy(d)
        for e in other['publicEvents']:
            for p in e['playerList']:p['role']='deliberately false';p['agentId']='sensitive'
        self.assertEqual(room['public'],normalize(other)['public'])
        self.assertNotIn('sensitive',json.dumps(room['public']));self.assertFalse(room['anomalies'])
    def test_invalid_or_conflicting_data(self):
        d=raw_room();d['publicEvents'][1]['index']=0
        with self.assertRaises(ValueError):normalize(d)
        d=raw_room();v=next(e for e in d['publicEvents'] if e['eventType']=='vote');v['voteToMockName']=v['mockName']
        with self.assertRaises(ValueError):normalize(d)
    def test_train_only_fit_and_duplicate_conflict(self):
        rs=[dict(normalize(raw_room(i)),sha256=str(i)) for i in range(10)];m=fit(rs);mut=copy.deepcopy(rs)
        for r in mut[6:]:r['labels']['roles']={s:'wolf' for s in SEATS};r['sha256']='different'
        self.assertEqual(m,fit(mut));self.assertEqual(m['train_rooms'],list(range(6)))
        with tempfile.TemporaryDirectory() as tmp:
            a=Path(tmp)/'a.json';b=Path(tmp)/'b.json';a.write_text(json.dumps(raw_room()),encoding='utf-8');b.write_bytes(a.read_bytes())
            self.assertEqual(len(load_rooms(tmp)),1)
            d=raw_room();d['result']['score']=-3;b.write_text(json.dumps(d),encoding='utf-8')
            with self.assertRaises(ValueError):load_rooms(tmp)
    def test_model_artifact_validated(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'x.json';p.write_text(json.dumps({'schema':1,'rates':{'x':{'k':3,'n':2,'mean':.6}}}))
            with self.assertRaises(ValueError):model(p)

class TestSnapshot(unittest.TestCase):
    def test_git_export_lfs_no_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'repo';root.mkdir();(root/'werewolf').mkdir();(root/'werewolf'/'app.py').write_text('version=1\n')
            payload=b'true-binary-resource';sha=hashlib.sha256(payload).hexdigest();p=root/'werewolf'/'test.npz';p.write_text(f'version https://git-lfs.github.com/spec/v1\noid sha256:{sha}\nsize {len(payload)}\n')
            def git(*args):return subprocess.check_output(['git','-C',str(root),*args],stderr=subprocess.DEVNULL).decode().strip()
            git('init');git('config','user.name','test');git('config','user.email','test@example.invalid');git('config','core.autocrlf','false');git('add','werewolf');git('commit','-m','base');head=git('rev-parse','HEAD');tree=git('rev-parse','HEAD^{tree}')
            p.write_bytes(payload);(root/'werewolf'/'app.py').write_text('version=2\n');before=git('status','--porcelain');dest=Path(tmp)/'snapshot';m=export(root,head,dest)
            self.assertEqual(m['git_tree'],tree);self.assertEqual((dest/'werewolf'/'app.py').read_text(),'version=1\n');self.assertEqual((dest/'werewolf'/'test.npz').read_bytes(),payload)
            self.assertEqual(git('status','--porcelain'),before);self.assertEqual(git('rev-parse','HEAD'),head);self.assertTrue(fingerprint(dest)['sha256'])
            with self.assertRaises(ValueError):export(root,head,dest)
            p.write_bytes(b'bad');bad=Path(tmp)/'bad'
            with self.assertRaises(ValueError):export(root,head,bad)
            self.assertFalse(bad.exists())

if __name__=='__main__':unittest.main()
