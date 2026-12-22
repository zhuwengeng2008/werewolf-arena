"""V3.1.1 review regressions: actual contextual routes, all six seats."""
import re
from dataclasses import replace
from arena.game import SEATS,Notice,Observation,Referee,terminal
from arena_lab.signals import parse
from arena_lab.tactical import Evidence,TacticalBot,beliefs,worlds,lineup
from arena_lab.branch import fork
from arena_lab.league import mixed_game
import unittest

class TestReview311(unittest.TestCase):
    def view(self,seat,role='villager',action='vote',day=1,notices=(),choices=None):
        return Observation(seat,role,action,day,None,tuple(t for t in SEATS if t!=seat) if choices is None else choices,(Notice('start',1,seat),*notices))
    def test_stance_scope_all_seats(self):
        for i,seat in enumerate(SEATS):
            a,b=SEATS[(i+1)%6],SEATS[(i+2)%6]
            p=lambda text:parse(text,seat=seat,contextual=True)
            for text in (f'我更倾向{a}是狼人',f'我不再支持{a}',f'我不太相信{a}',f'{b}认为应该支持{a}',f'我不怀疑{a}',f'{b}说，我支持{a}',f'大家认为，我支持{a}',f'我不再站边{a}',f'我没有说我支持{a}',f'我更倾向{a}是狼人，或{b}',f'如果我是狼，我支持{a}',f'我支持{a}，前提是{b}是预言家',f'我支持{a}，或者{b}',f'“我支持{a}”',f'你说我支持{a}？'):
                with self.subTest(seat=seat,text=text):self.assertFalse(p(text).supports)
            self.assertEqual(p(f'我更倾向{a}是狼人').identity_suspects,(a,))
            self.assertEqual(p(f'我不太相信{a}').challenges,(a,))
            self.assertFalse(p(f'我不怀疑{a}').challenges)
            self.assertFalse(p(f'我支持{a}。我不再支持{a}。').supports)
            self.assertEqual(p(f'我暂时站边{a}。').supports,(a,))
            self.assertEqual(p(f'我支持{a}。我不信{a}。').challenges,(a,))
            self.assertEqual(p(f'我支持{a}。我不信{a}。').supports,())
    def test_vote_and_report_scope_all_seats(self):
        for i,seat in enumerate(SEATS):
            a,b,c=SEATS[(i+1)%6],SEATS[(i+2)%6],SEATS[(i+3)%6]
            p=lambda text,prev='':parse(text,prev,seat=seat,contextual=True)
            self.assertEqual(p(f'我是{seat}，预言家。昨晚查验{a}，结果{a}是好人。').reports,((a,'good'),))
            self.assertEqual(p(f'我是预言家。昨晚查验{a}，确认他是狼人。').reports,((a,'wolf'),))
            self.assertEqual(p(f'我是预言家。已验{a}、{b}均为好人。').reports,((a,'good'),(b,'good')))
            self.assertEqual(p(f'我是预言家。{b}报{a}查杀，我不认可。昨晚查验{c}，{c}是狼人。').reports,((c,'wolf'),))
            for text in (f'我是{a}预言家。查验{b}是狼人。', f'{a}说，我查验{b}是狼人。', f'我没验{a}是狼人。', f'查验{a}，{b}是狼人。', f'如果我验{a}是狼，就公布。',f'“查验{a}是狼人”。',f'我退水。查验{a}是狼人。'):
                with self.subTest(seat=seat,text=text):self.assertFalse(p(text,'seer').reports)
            for text in (f'{a}认为应该投{b}。',f'{a}说，我今天投{b}。',f'我不投{a}。',f'我今天投{a}或{b}。',f'我今天投{a}，如果{b}是狼。',f'我今天投{a}。我今天投{b}。'):
                with self.subTest(seat=seat,text=text):self.assertFalse(p(text).intent)
            self.assertEqual(p(f'我今天投{a}。我改投{b}。').intent,b)
            self.assertTrue(p(f'我今天投{a}。我改投{b}。').vote_change)
            self.assertFalse(p(f'我今天投{a}。我撤回票向。').intent)
            self.assertEqual(p(f'今天请大家统一投{a}。').intent,a)
            self.assertFalse(p(f'{b}说我用解药救了{a}。').saved)
            self.assertEqual(p(f'我是女巫。我用解药救了{a}。').saved,a)
    def test_real_vote_no_inverted_alliance(self):
        # V3.1 changes 2号 -> 4号 solely by falsely treating a suspicion of
        # 3号 as allegiance to 3号. This is a real TacticalBot vote fixture.
        for shift in range(6):
            s=lambda n:SEATS[(n-1+shift)%6]
            base=(Notice('discuss',1,s(6),'我没有明确站边。'),Notice('discuss',1,s(2),'我今天投'+s(1)+'。'),Notice('discuss',1,s(3),'我今天投'+s(4)+'。'),Notice('discuss',1,s(5),'我今天投'+s(1)+'。'))
            v=self.view(s(1),notices=base);bot=TacticalBot('dissenter',76,s(1),contextual=True)
            expected=bot.act(v)
            for speech in ('我更倾向'+s(3)+'是狼人。','我不再支持'+s(3)+'。','我不太相信'+s(3)+'。',s(2)+'认为应该支持'+s(3)+'。','我不怀疑'+s(3)+'。'):
                changed=replace(v,notices=(v.notices[0],Notice('discuss',1,s(6),speech),*v.notices[2:]))
                with self.subTest(shift=shift,speech=speech):
                    self.assertFalse(Evidence(changed,contextual=True).supports[s(6)])
                    self.assertEqual(bot.act(changed),expected)
                    self.assertIn(expected,v.choices)
    def test_claim_retraction_and_private_roles(self):
        for i,seat in enumerate(SEATS):
            a,b,c=SEATS[(i+1)%6],SEATS[(i+2)%6],SEATS[(i+3)%6]
            n=(Notice('discuss',1,a,'我是预言家。查验'+b+'是狼人。'),Notice('discuss',1,a,'查验'+b+'是好人。'),Notice('discuss',1,a,'我退水。'),Notice('discuss',1,a,'我是女巫。我用解药救了'+c+'。'))
            e=Evidence(self.view(seat,notices=n),contextual=True)
            self.assertEqual(e.claims[a],'witch');self.assertFalse(e.reports[a]);self.assertNotIn(a,e.conflicts);self.assertEqual(e.saved[a],c)
            good=self.view(seat,'seer',day=2,notices=(Notice('skill_result',1,b,b+'是好人'),Notice('skill_result',2,c,c+'是狼人'),Notice('discuss',2,a,'我今天投'+b+'。')))
            bot=TacticalBot('adaptive',41,seat,contextual=True);self.assertEqual(bot.act(good),c)
            self.assertEqual(Evidence(good,contextual=True).checks,{b:'good',c:'wolf'})
            as_villager=replace(good,role='villager');self.assertFalse(Evidence(as_villager,contextual=True).checks)
    def test_future_and_current_skill_boundary(self):
        for i,seat in enumerate(SEATS):
            a,b=SEATS[(i+1)%6],SEATS[(i+2)%6]
            base=self.view(seat,'seer','skill',2,(Notice('skill_result',1,a,a+'是好人'),))
            bad=replace(base,notices=base.notices+(Notice('skill_result',2,b,b+'是狼人'),Notice('skill_result',3,b,b+'是狼人'),Notice('discuss',2,b,'我是预言家。查验'+seat+'是狼人。'),Notice('vote',2,b,a)))
            self.assertEqual(Evidence(base,contextual=True).checks,Evidence(bad,contextual=True).checks)
            bot=TacticalBot('adaptive',42,seat,contextual=True);self.assertEqual(bot.act(base),bot.act(bad))
            self.assertNotEqual(bot.act(base),a)
    def test_public_listener_does_not_inherit_observer_private_checks(self):
        from arena_lab.contextual_good import public_listener_risks
        for i,seat in enumerate(SEATS):
            a,b=SEATS[(i+1)%6],SEATS[(i+2)%6]
            public=(Notice('discuss',1,b,'我是预言家。查验'+a+'是狼人。'),)
            v=self.view(seat,'seer',notices=public+(Notice('skill_result',1,a,a+'是狼人'),));v2=replace(v,notices=public+(Notice('skill_result',1,a,a+'是好人'),))
            e1=Evidence(v,contextual=True);e2=Evidence(v2,contextual=True)
            risks1=public_listener_risks(e1,e1.alive,worlds(),'adaptive',{});risks2=public_listener_risks(e2,e2.alive,worlds(),'adaptive',{})
            self.assertEqual(risks1,risks2)
            for (s,r),risk in risks1.items():self.assertAlmostEqual(sum(risk.values()),2.0);self.assertAlmostEqual(risk[s],0.0)
            for v,e,side in ((v,e1,'wolf'),(v2,e2,'good')):
                b1=beliefs(v,e,'adaptive',True,{})
                self.assertTrue(b1);self.assertAlmostEqual(sum(p for w,p in b1),1.0)
                self.assertTrue(all(p>0 and w[seat]=='seer' and (w[a]=='wolf')==(side=='wolf') for w,p in b1))
    def test_nonfinite_model_is_rejected(self):
        from arena_lab.__main__ import model
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'model.json';p.write_text('{"schema":1,"rates":{"x":{"k":1,"n":2,"mean":NaN}}}')
            with self.assertRaises(ValueError):model(p)

    def test_actual_contextual_entrypoints_and_fork(self):
        for mode in ('l4-v31','stress-v31'):
            for seed in (102011,102012):
                bots={s:TacticalBot(st,seed,s,contextual=True) for s,st in lineup(seed,mode).items()}
                r=Referee(seed,bots,True).run()
                actual=mixed_game(seed,{},mode=mode)
                self.assertEqual({k:actual[k] for k in r},r)
                self.assertFalse(r['invalid'])
                actions=[e for e in r['events'] if e['event']=='action'];idx=next(i for i,a in enumerate(actions) if a['phase']=='vote');a=actions[idx];target=next(t for t in a['choices'] if t!=a['result'])
                branch=fork(r,idx,target,mode=mode);self.assertEqual(branch['baseline'],r);self.assertFalse(branch['candidate']['invalid'])
    def test_notification_boundary_in_contextual_games(self):
        # Observe real referee inputs, not omniscient reconstructed strategy views.
        from dataclasses import asdict
        from arena.game import dealt_roles
        for mode in ('l4-v31','stress-v31'):
            for seed in range(102100,102106):
                roles=dealt_roles(seed);views=[]
                class Observe:
                    def __init__(self,bot):self.bot=bot
                    def act(self,v):views.append(v);return self.bot.act(v)
                r=Referee(seed,{s:Observe(TacticalBot(st,seed,s,contextual=True)) for s,st in lineup(seed,mode).items()},True).run()
                self.assertFalse(r['invalid']);actions=iter(views);inboxes={s:[] for s in SEATS};living=set(SEATS)
                for event in r['events']:
                    if event['event']=='notice':
                        n=Notice(event['status'],event['round'],event['name'],event['message']);rc=event['recipients']
                        if n.status=='start':self.assertEqual(rc,[n.name])
                        elif n.status=='wolf_speech':self.assertEqual(set(rc),{s for s in living if roles[s]=='wolf'}-{n.name})
                        elif n.status=='skill_result':
                            if n.message and n.message.startswith('女巫'):self.assertEqual(rc,[s for s in SEATS if roles[s]=='witch'])
                            elif n.message and '是' in n.message:self.assertEqual(rc,[s for s in SEATS if roles[s]=='seer'])
                            else:self.assertEqual(set(rc),{s for s in living if roles[s]=='wolf'})
                        else:self.assertEqual(set(rc),set(SEATS))
                        if n.status in ('night_info','vote_result') and '出局' in (n.message or ''):
                            living.difference_update(re.findall(r'[1-6]号',n.message))
                        for s in rc:inboxes[s].append(n)
                    else:
                        v=next(actions);self.assertEqual(v.notices,tuple(inboxes[v.seat]));self.assertEqual(v.role,roles[v.seat]);self.assertEqual(v.seat,event['seat']);self.assertEqual(v.action,event['phase'])
                        if v.action=='vote':self.assertFalse(any(n.status=='vote' and n.round==v.round for n in v.notices))
                self.assertIsNone(next(actions,None))

if __name__=='__main__':unittest.main()
