"""Independent seat-visible opponents. No Agent imports or referee role access.

Public claims are noisy likelihoods, never authenticated role facts. Posterior
worlds are hypotheses, while actual hidden roles are used only by the referee.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import permutations
from functools import lru_cache
import random
import re
import unicodedata
from .game import SEATS, ROLES, Observation, plurality

ROLE = re.compile(r'(?:^|[,，:：])\s*(?:本人|我)(?:是|才是|就是真|是真)?\s*(?:[1-6]号\s*)?(?:真)?(预言家|女巫)(?:身份|牌)?(?=$|[,，。.!！]|，)')
CHECK = re.compile(r'(?:查验|查了|验了|验过|验)\s*([1-6]号)\s*(?:[,，]\s*(?:他|她)?\s*)?(?:的)?(?:查验)?(?:结果)?\s*(?:是|为|显示|[:：])?\s*(不是狼人|非狼人|狼人|好人|金水|查杀)')
DIRECT_CHECK = re.compile(r'(?:^|[,，])\s*(?:结果(?:是|为)?\s*)?([1-6]号)\s*(?:是|为|[:：])\s*(不是狼人|非狼人|狼人|好人|金水|查杀)(?=$|[,，。.!！])')
VOTE = re.compile(r'(?:我(?:今天|本轮|这轮)?(?:倾向|建议|决定|会|要|准备|先|优先)?(?:今天|本轮)?|(?:今天|本轮)?(?:建议|请)(?:大家|好人|全员)?|今天|本轮|改投|转投|主票|归票)\s*(?:集中|统一|优先|先|全票)*(?:票投给|投票给|投给|投|出|票|归票)?\s*[:：]?\s*([1-6])\s*号?(?![0-9票人])(?=$|[,，。.!！;；:：、/]|或|和|与|避免|以)')
# Explicit action required: avoid treating plain "今天3号" as a vote.
VOTE_CUE = re.compile(r'投|出|主票|归票|集中票|统一票|全票')
UNSAFE = re.compile(r'如果|假如|假设|倘若|若|除非|只要|否则|(?:[1-6]号|他|她|别人|对方)\s*(?:说|声称|表示|建议|主张|喊|认为)|(?:不|别|勿|没有|没|反对|否认|可能|不确定|尚未)\s*(?:要|会|想|建议|认为|应该|再|今天|本轮|优先)*\s*(?:投|出|主票|归票|是|验|查)|昨天|上轮|上一轮|前天')
ALTERNATIVE = re.compile(r'^\s*[,，]?\s*(?:或(?:者)?|还是|与|和|、|/|以及)\s*(?:投|出|改投)?\s*[1-6]')
LEAK = re.compile(r'[1-6]号\s*被(?:提议|建议|商量|决定)(?:击杀|刀掉|袭击|杀掉)|(?:我们|我和[1-6]号)(?:昨晚|夜里|夜间|晚上)?(?:商量|讨论|决定|选择)(?:要)?(?:刀|击杀|袭击)\s*[1-6]号')
LEAK_HEDGE = re.compile(r'可能|猜|怀疑|推测|据说|如果|假设|若|听说|声称|女巫.{0,8}(?:说|报)|(?:[1-6]号|他|她)\s*说')
QUOTE = re.compile(r'“[^”]*”|「[^」]*」|『[^』]*』|"[^"]*"|‘[^’]*’')
SEAT = re.compile(r'[1-6]号')


def clean(text):
    return QUOTE.sub('〔引语〕', unicodedata.normalize('NFKC', str(text or '')))


@dataclass(frozen=True)
class Signals:
    role: str = ''
    reports: tuple = ()
    vote: str = ''
    leak: bool = False
    retract: bool = False


def analyze(text, previously_seer=False, round_no=None):
    """Bounded, independently implemented grammar; abstain on ambiguity."""
    text = clean(text)
    if re.search(r'(?:[1-6]号|他|她|别人|对方)\s*(?:说|声称|表示)\s*:\s*(?:我|今天|本轮|主票)', text):
        return Signals()
    role, reports, vote, ambiguous, leak, retract = '', [], '', False, False, False
    # No semicolon split: a condition can govern several clauses.
    parts = re.split(r'([。.!！?？\n])', text)
    for i in range(0,len(parts),2):
        sentence=parts[i]
        if not sentence or (i+1<len(parts) and parts[i+1] in ('?','？')):
            continue
        if re.search(r'(?:我)?(?:撤回|取消|放弃)(?:之前的|原来的|我的)*主票|我(?:现在|今天)?(?:不再|暂不|不)投', sentence):
            vote,ambiguous='',False
        if re.search(r'我(?:不是|不再是|退水|撤回).{0,5}预言家|我退水',sentence):
            retract=True
        for m in LEAK.finditer(sentence):
            # A later hypothesis about motive must not excuse an earlier
            # unqualified assertion of a concrete private proposal.
            prefix=sentence[:m.start()]
            local=re.split(r"[,，;；]",prefix)[-1]
            suffix=re.split(r"[,，;；]",sentence[m.end():])[0]
            if (not LEAK_HEDGE.search(local)
                    and not re.search(r"(?:[1-6]号|他|她|女巫|对方)\s*(?:说|报|声称)",prefix)
                    and not re.search(r"只是推测|只是猜|是否|可能性|尚未确认|未经证实",suffix)):
                leak=True
        for m in ROLE.finditer(sentence):
            if not UNSAFE.search(sentence[:m.start()+1]):
                role={'预言家':'seer','女巫':'witch'}[m.group(1)]
        if (role=='seer' or previously_seer) and not retract:
            for pattern in (CHECK,DIRECT_CHECK):
                for m in pattern.finditer(sentence):
                    if UNSAFE.search(sentence[:m.start()]):
                        continue
                    t,s=m.groups(); item=(t,'wolf' if s in ('狼人','查杀') else 'good')
                    if item not in reports: reports.append(item)
        for m in VOTE.finditer(sentence):
            if not VOTE_CUE.search(m.group(0)) or UNSAFE.search(sentence[:m.start()]+m.group(0)):
                continue
            # Guard past day references and attributed subjects outside regex.
            prefix=sentence[:m.start()]
            if re.search(r'(?:[1-6]号|他|她|对方)\s*$',prefix): continue
            days=re.findall(r'第([0-9]+)天',prefix)
            if round_no is not None and any(int(d)!=round_no for d in days): continue
            tail=sentence[m.end():]
            if ALTERNATIVE.match(tail) or re.match(r'[,，]?\s*(?:前提是|条件是|除非|如果|若)',tail):
                vote,ambiguous='',True; break
            target=m.group(1)+'号'
            if m.group(0).startswith(('改投','转投')):
                vote,ambiguous=target,False
            elif not ambiguous:
                if vote and vote!=target: vote,ambiguous='',True
                else: vote=target
    return Signals(role,tuple(reports),vote if not ambiguous else '',leak,retract)


class Ledger:
    def __init__(self,view):
        self.claims={}; self.reports=defaultdict(set); self.intents={}; self.leaks=set()
        self.dead=set(); self.ballots={}; self.settled=set(); self.retracted=set()
        self.checks={}; self.mate=None
        # Only observations supplied by the referee; no global role table.
        for n in view.notices:
            if n.round>view.round: continue
            text=n.message or ''
            if n.status=='start' and view.role=='wolf':
                m=re.fullmatch(r'你的队友是([1-6]号)',text)
                if m: self.mate=m.group(1)
            elif n.status=='skill_result' and view.role=='seer':
                m=re.fullmatch(r'([1-6]号)是(狼人|好人)',text)
                if m: self.checks[m.group(1)]='wolf' if m.group(2)=='狼人' else 'good'
            elif n.status=='discuss' and n.name in SEATS:
                signal=analyze(text,self.claims.get(n.name)=='seer',n.round)
                if signal.retract: self.retracted.add(n.name)
                if signal.role: self.claims[n.name]=signal.role
                self.reports[n.name].update((t,s) for t,s in signal.reports if t!=n.name)
                if n.round not in self.settled:
                    self.intents[n.round,n.name]=signal.vote
                if signal.leak: self.leaks.add(n.name)
            elif n.status=='vote' and n.name in SEATS and text in SEATS:
                self.ballots.setdefault((n.round,n.name),set()).add(text)
            elif n.status=='vote_result':
                self.settled.add(n.round)
                if n.name in SEATS: self.dead.add(n.name)
                elif '出局' in text: self.dead.update(SEAT.findall(text))
            elif n.status=='night_info' and '出局' in text:
                self.dead.update(SEAT.findall(text))
        self.mismatch={s for (r,s),targets in self.ballots.items() if r<view.round and r in self.settled
                       and len(targets)==1 and self.intents.get((r,s))
                       and self.intents[r,s] not in targets}
        self.current={s:t for (r,s),t in self.intents.items() if r==view.round and t and s not in self.dead}


@lru_cache(maxsize=1)
def all_worlds():
    return tuple(sorted(set(permutations(ROLES))))


def posterior(view,ledger,style):
    """Enumerate independent hypotheses consistent with trusted role evidence."""
    worlds=[]; total=0.0
    alive=set(SEATS)-ledger.dead
    # Current day legal census is authoritative in this arena.
    if view.action in ('vote','discuss') and view.choices:
        alive=set(view.choices)|{view.seat}
    for roles in all_worlds():
        world=dict(zip(SEATS,roles))
        if world[view.seat]!=view.role or (ledger.mate and world[ledger.mate]!='wolf'): continue
        if any((world[t]=='wolf')!=(s=='wolf') for t,s in ledger.checks.items()): continue
        if view.action in ('vote','discuss') and view.choices:
            nw=sum(world[s]=='wolf' for s in alive)
            if not 0<nw<len(alive)-nw: continue
        weight=1.0
        for sp,claim in ledger.claims.items():
            if sp in ledger.retracted: continue
            actual=world[sp]
            if actual==claim: weight*=1.6
            elif actual=='wolf': weight*=1.0
            else: weight*=0.35
            if claim=='seer' and actual=='seer':
                for target,side in sorted(ledger.reports[sp]):
                    # Distinct claim reports only; repeat speeches add no weight.
                    weight*=(1.8 if (world[target]=='wolf')==(side=='wolf') else 0.09)
        if style in ('auditor','tactician','reasoner','deceiver','skeptic'):
            for sp in ledger.leaks:
                if world[sp]=='wolf': weight*=4.0 if style=='auditor' else 2.5
            for sp in ledger.mismatch:
                if world[sp]=='wolf': weight*=1.25
        # A skeptical held-out style attenuates all public likelihood ratios.
        if style=='skeptic': weight=weight**0.5
        worlds.append((world,weight)); total+=weight
    return [(w,p/total) for w,p in worlds] if total else []


class StrongBot:
    STYLES=('reasoner','auditor','deceiver','tactician','skeptic')
    def __init__(self,style,seed,seat):
        if style not in self.STYLES: raise ValueError('unknown strong bot style')
        self.style=style; self.rng=random.Random(f'{seed}:{seat}:{style}')
        self.fake_checks={}

    def pick(self,scores,choices):
        high=max(scores[x] for x in choices)
        return self.rng.choice(sorted(x for x in choices if abs(scores[x]-high)<1e-10))

    def risks(self,view,ledger,worlds):
        return {s:sum(p for w,p in worlds if w[s]=='wolf') if worlds else 0.5 for s in SEATS}

    def terminal_value(self,view,ledger,worlds,risks):
        """Two transparent ballot hypotheses, not ground-truth opponent votes."""
        living=set(view.choices)|{view.seat}; out={s:0.0 for s in view.choices}
        for world,p in worlds:
            wolves={s for s in living if world[s]=='wolf'}
            if len(wolves)!=1: continue
            for honor in (False,True):
                votes=[]
                for s in sorted(living-{view.seat}):
                    options=sorted(living-{s})
                    stated=ledger.current.get(s)
                    if world[s]=='wolf':
                        # In this hypothetical world the lone wolf can exploit
                        # pressure on a good player; no actual hidden role read.
                        target=max(options,key=lambda x:(sum(t==x for t in ledger.current.values()),-risks[x],x))
                    elif honor and stated in options: target=stated
                    else: target=max(options,key=lambda x:(risks[x],x))
                    votes.append(target)
                for target in out:
                    out[target]+=p*0.5*(plurality(votes+[target]) in wolves)
        return out

    def act(self,view):
        ledger=Ledger(view); worlds=posterior(view,ledger,self.style); risk=self.risks(view,ledger,worlds)
        choices=tuple(s for s in view.choices if s in SEATS and s!=view.seat)
        if view.action=='discuss' and not choices:
            return '遗言：请核对主持人的实票和公开声明，不把推断当查验。'
        if view.role=='wolf':
            targets=tuple(s for s in choices if s!=ledger.mate)
            if not targets: return None
            if view.action in ('wolf_speech','skill'):
                private=[re.fullmatch(r'今晚刀([1-6]号)[。.]?',n.message or '') for n in view.notices
                         if n.status=='wolf_speech' and n.round==view.round]
                proposed=next((m.group(1) for m in reversed(private) if m and m.group(1) in targets),None)
                scores={s:sum(p*(2*(w[s]=='seer')+(w[s]=='witch')) for w,p in worlds) for s in targets}
                target=proposed or self.pick(scores,targets)
                return f'今晚刀{target}。' if view.action=='wolf_speech' else target
            # Wolves coordinate on a plausible non-teammate, not their private knife.
            scores={s:sum(t==s for sp,t in ledger.current.items() if sp!=view.seat)+
                    2*(ledger.claims.get(s)=='seer') for s in targets}
            bluff=(self.style=='deceiver' and (not ledger.mate or view.seat<ledger.mate))
            if bluff:
                if view.round not in self.fake_checks:
                    self.fake_checks[view.round]=self.pick(scores,targets)
                target=self.fake_checks[view.round]
                if target in targets: scores[target]+=3
            target=self.pick(scores,targets)
            if view.action=='vote': return target
            if bluff:
                reports='，'.join(f'查验{s}是狼人' for s in dict.fromkeys(self.fake_checks.values()))
                return f'我是预言家，{reports}。今天建议集中票{target}。'
            return f'目前{target}的公开身份说法或票向需要核对。我今天投{target}。'
        if view.action=='skill' and view.role=='seer':
            options=tuple(s for s in choices if s not in ledger.checks) or choices
            return self.pick({s:risk[s]*(1-risk[s]) for s in options},options)
        if view.action=='skill' and view.role=='witch':
            saves=[x for x in view.choices if x.startswith('救')]
            if saves: return saves[0]  # L2 prioritizes retaining a living seat
            poisons=tuple(x[1:] for x in view.choices if x.startswith('毒'))
            if poisons:
                target=self.pick(risk,poisons)
                if risk[target]>=0.85: return '毒'+target
            return '不使用'
        if not choices: return None
        scores={s:risk[s]+0.10*sum((1-risk[sp]) for sp,t in ledger.current.items()
                                      if t==s and sp!=view.seat) for s in choices}
        if self.style=='tactician' and len(choices)==3 and worlds:
            value=self.terminal_value(view,ledger,worlds,risk)
            scores={s:0.7*value[s]+0.3*scores[s] for s in choices}
        # Private seer check is hard evidence, never outvoted by public claims.
        checked_wolf=tuple(s for s in choices if ledger.checks.get(s)=='wolf')
        eligible=checked_wolf or tuple(s for s in choices if ledger.checks.get(s)!='good') or choices
        target=self.pick(scores,eligible)
        if view.action=='vote': return target
        if view.role=='seer' and ledger.checks:
            reports='，'.join(f'查验{s}是'+('狼人' if side=='wolf' else '好人') for s,side in ledger.checks.items())
            return f'我是预言家，{reports}。今天建议集中票{target}。'
        if self.style=='auditor' and ledger.leaks.intersection(choices):
            source=max(sorted(ledger.leaks.intersection(choices)),key=lambda s:risk[s])
            return f'{source}提到未获公开确认的夜间击杀提议，需解释信息来源；这不是查杀。综合其他证据，我今天投{target}。'
        if target in ledger.leaks:
            return f'{target}提到未获公开确认的夜间击杀提议，需解释信息来源；这不是查杀。我今天投{target}。'
        if target in ledger.mismatch:
            return f'{target}之前公开票向与已结算实票不同，请解释改票依据。我今天投{target}。'
        if len([s for s,r in ledger.claims.items() if r=='seer' and s not in ledger.retracted])>1:
            return f'场上有预言家对跳，不能把任何自述当官方查验。综合矛盾报验与公开票向，我今天投{target}。'
        return f'综合当前公开声明和已结算票型，我今天投{target}，请核对依据。'
