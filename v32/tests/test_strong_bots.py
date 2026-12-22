"""Independent opponent tests; all policies receive only Observation."""
import unittest
from arena.bots import RuleBot, PRESETS
from arena.game import Notice, Observation, Referee, SEATS
from arena.modes import lineup, make_bot
from arena.strong_bots import StrongBot, Ledger, analyze, posterior
from arena.replay_metrics import summarize


def view(seat='6号',role='villager',notices=(),choices=None,day=1,action='vote'):
    return Observation(seat,role,action,day,None,tuple(s for s in SEATS if s!=seat) if choices is None else choices,tuple(notices))


class TestStrongBots(unittest.TestCase):
    def test_parse_multiple_reports_and_explicit_role(self):
        for i in range(6):
            a,b,c=[SEATS[(n+i)%6] for n in range(3)]
            signal=analyze(f'我是{a}预言家，昨晚查验{b}是好人，查验{c}是狼人。今天建议集中票{c}。')
            self.assertEqual(signal.role,'seer')
            self.assertEqual(set(signal.reports),{(b,'good'),(c,'wolf')})
            self.assertEqual(signal.vote,c)
    def test_unsafe_intents_and_changes(self):
        for a in SEATS:
            for text in (f'我不建议投{a}。',f'如果没有报验，我会投{a}。',
                         f'2号说：我今天投{a}。今天建议投1号。',f'我投{a}或1号。',
                         f'昨天我投{a}。',f'我建议投{a}？',f'我投{a}。取消主票。',
                         f'我投{a}，除非有反证。', f'若无反证；我投{a}。'):
                with self.subTest(text=text): self.assertEqual(analyze(text).vote,'')
            b=next(s for s in SEATS if s!=a)
            self.assertEqual(analyze(f'我今天投{a}。改投{b}。').vote,b)
        self.assertEqual(analyze('我是预言家。3号声称验4号是狼。').reports,())
    def test_real_leak_and_hypotheses(self):
        self.assertTrue(analyze('对于3号被提议击杀的情况，虽然他是目标。').leak)
        for s in SEATS:
            self.assertTrue(analyze(f'对于{s}被提议击杀的情况。').leak)
            self.assertTrue(analyze(f'对于{s}被提议击杀的情况，虽然他是目标，但仅凭此点不足以定罪，毕竟狼队也可能故意制造假象。').leak)
            self.assertFalse(analyze(f'若有证据证实{s}被提议击杀，需要解释。').leak)
            self.assertFalse(analyze(f'我猜{s}被提议击杀。').leak)
            self.assertFalse(analyze(f'2号说“{s}被提议击杀”。').leak)
    def test_claim_conflict_posterior_and_private_constraints(self):
        for i in range(6):
            a,b,c,me,other,last=[SEATS[(n+i)%6] for n in range(6)]
            n=[Notice('discuss',1,a,f'我是预言家，查验{c}是狼人。今天投{c}。'),Notice('discuss',1,b,f'我是预言家，查验{c}是好人。'),Notice('discuss',1,c,f'我是女巫。今天建议集中票{a}。')]
            v=view(me,notices=n); l=Ledger(v); worlds=posterior(v,l,'reasoner')
            self.assertAlmostEqual(sum(p for _,p in worlds),1)
            self.assertTrue(all(w[me]=='villager' for w,p in worlds))
            self.assertTrue(any(w[a]=='seer' for w,p in worlds))
            self.assertTrue(any(w[b]=='seer' for w,p in worlds))
            # Contradictory public accounts do not become hard roles.
            self.assertEqual(StrongBot('reasoner',1,me).act(v),a)
            n.append(Notice('skill_result',1,message=f'{c}是好人'))
            sv=view(me,'seer',n); sl=Ledger(sv)
            self.assertTrue(all(w[c]!='wolf' for w,p in posterior(sv,sl,'reasoner')))
            self.assertNotEqual(StrongBot('tactician',1,me).act(sv),c)
    def test_settled_vote_audit_no_future_or_last_words_overwrite(self):
        n=[Notice('discuss',1,'2号','今天建议投3号。'),Notice('vote',1,'2号','4号'),Notice('vote_result',1,'2号','2号被投票出局'),Notice('discuss',1,'2号','我今天投4号。'),Notice('discuss',3,'5号','我是预言家，查验6号是狼人。')]
        l=Ledger(view(notices=n,day=2));self.assertEqual(l.mismatch,{'2号'});self.assertNotIn('5号',l.claims)
        self.assertFalse(Ledger(view(notices=n[:2],day=2)).mismatch)
    def test_four_seat_hypotheses_and_value(self):
        v=view('6号',notices=[Notice('night_info',2,message='昨晚1号、2号出局')],choices=('3号','4号','5号'),day=2)
        l=Ledger(v);w=posterior(v,l,'tactician'); b=StrongBot('tactician',1,'6号')
        self.assertTrue(w);self.assertTrue(all(sum(world[s]=='wolf' for s in ('3号','4号','5号','6号'))==1 for world,p in w))
        self.assertTrue(all(0<=x<=1.00000001 for x in b.terminal_value(v,l,w,b.risks(v,l,w)).values()))
        self.assertIn(b.act(v),v.choices)
    def test_bluff_and_wolf_coordination_no_public_knife_receipt(self):
        n=[Notice('start',1,'1号','你的队友是2号'),Notice('wolf_speech',1,'2号','今晚刀4号。'),Notice('skill_result',1,'4号')]
        b=StrongBot('deceiver',1,'1号'); v=view('1号','wolf',n,action='skill')
        self.assertEqual(b.act(v),'4号')
        text=b.act(view('1号','wolf',n,action='discuss'))
        self.assertEqual(analyze(text).role,'seer');self.assertFalse(analyze(text).leak)
        self.assertNotIn(analyze(text).vote,('1号','2号'))
    def test_mixed_lineup_and_deterministic_replays(self):
        def game(seed,mode):
            return Referee(seed,{s:make_bot(seed,s,style) for s,style in lineup(seed,mode).items()},record=True).run()
        for mode in ('l1','l2','l3'):
            for seed in range(300,305):
                a=game(seed,mode); self.assertEqual(a,game(seed,mode)); self.assertFalse(a['invalid'])
                self.assertEqual(set(summarize(a)),set(SEATS))
        self.assertGreater(len(set(lineup(1,'l2').values())),2)
        self.assertNotEqual(lineup(1,'l2'),lineup(1,'l3'))

if __name__=='__main__': unittest.main()
