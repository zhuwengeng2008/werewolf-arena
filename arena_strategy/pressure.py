"""Frozen S6C opponent pressure definitions; synthetic, not population model."""
import hashlib,re
from collections import Counter
from arena.game import SEATS
from arena_lab.tactical import TacticalBot
class Pressure(TacticalBot):
    def act(self,v):
        text=super().act(v)
        if v.action!='discuss' or not text or not v.choices:return text
        # This deliberately adversarial lineup has wolves make public
        # counterclaims on the first day. Decisions use only their own view.
        if v.role=='wolf' and v.round==1 and '我是预言家' not in text:
            from arena_lab.tactical import Evidence
            e=Evidence(v,contextual=True)
            targets=sorted(s for s in v.choices if s!=e.mate)
            if targets:
                target=self.pick(v,{s:0 for s in targets},targets,'e04-pressure-check')
                text=f'我是预言家。昨晚查验{target}是狼人。今天优先投{target}。'
        if '我是预言家' not in text:return text
        own=set(re.findall(r'查验([1-6]号)是(?:狼人|好人)',text))
        for notice in reversed(v.notices):
            if notice.status!='discuss' or notice.name==v.seat or notice.round!=v.round:continue
            message=notice.message or ''
            if '我是预言家' not in message:continue
            for target,side in re.findall(r'查验([1-6]号)是(狼人|好人)',message):
                if target not in own and target!=v.seat and len(text)<180:
                    verb='查杀' if side=='狼人' else '报了金水'
                    return text+f'{notice.name}对跳预言家并{verb}{target}，这条是他的报验。'
        return text

class StancePressure(Pressure):
    def act(self,v):
        text=super().act(v)
        if v.action!='discuss' or not text or not v.choices:return text
        # Quote an actual earlier current-round first-person declaration, without
        # borrowing the declaration as the current speaker's own vote.
        for n in reversed(v.notices):
            if n.status!='discuss' or n.round!=v.round or not n.name or n.name==v.seat:continue
            match=re.search(r'我今天投([1-6]号)',n.message or '')
            if match and len(text)<160:
                return text+f'{n.name}一上来就归票{match[1]}，理由需要核对。'
        return text

class CompactPressure(Pressure):
    """Research-only first-night speech surface variants, never change a verdict.
    Uses only the bot's emitted text and own public seat. Both arms identical.
    Keep the ordinary pressure bot semantics; round 2+ unchanged.
    """
    def act(self,v):
        text=super().act(v)
        if v.action!='discuss' or v.round!=1 or not v.choices or not isinstance(text,str):
            return text
        hit=re.match(r'^我是预言家。(?:昨晚)?查验([1-6]号)是(好人|狼人)。',text)
        if not hit:return text
        variant=(int(hashlib.sha256(f'compact:{self.seat}:{v.round}'.encode()).hexdigest(),16)%3)
        header=f'我{v.seat}，预言家。' if variant!=1 else '我是预言家。'
        report=f'昨晚验{hit[1]}{hit[2]}。' if variant!=0 else f'昨晚查验{hit[1]}是{hit[2]}。'
        return header+report+text[hit.end():]


class LateReportPressure(TacticalBot):
    """Synthetic delayed disclosure pressure, all decisions seat-local.

    True seer withholds first-day results; on night two prioritizes a living
    previously-voted player not already checked. Wolf bluff claims are
    suppressed in this lineup. Never manufacture a true seer's verdict.
    """
    fake=False
    def act(self,v):
        from arena_lab.tactical import Evidence
        e=Evidence(v,contextual=True)
        options=tuple(t for t in v.choices if t in SEATS and t!=v.seat)
        if v.action=='skill' and v.role=='seer' and v.round==2:
            targets=[t for t in options if t not in e.checks]
            prior=Counter(e.prior.get(1,{}).values())
            if targets:return self.pick(v,prior,targets,'late-disclosure-check')
        text=super().act(v)
        if v.action!='discuss' or not options or not isinstance(text,str):return text
        hits=re.findall(r'我今天投([1-6]号)',text)
        neutral=(f'先结合公开发言核对，今天我投{hits[-1]}。' if hits and hits[-1] in options else '先核对本轮发言和实际票型。')
        if v.role=='seer' and v.round<=(2 if self.fake else 1):return neutral
        if v.role=='wolf':
            if self.fake and v.round==2 and (e.mate not in e.alive or v.seat<e.mate):
                # A wolf may manufacture a plausible gold report on a player
                # whom living players voted yesterday, using only public ballots.
                prior=Counter(t for s,t in e.prior.get(1,{}).items() if s in e.alive and s!=v.seat)
                if options:
                    target=self.pick(v,prior,options,'late-fake-gold')
                    return f'我是预言家。昨晚查验{target}是好人。'+neutral
            if '我是预言家' in text:return neutral
        if v.role=='villager' and '我是预言家' in text:return neutral
        return text

class LateFakeReportPressure(LateReportPressure):
    fake=True


class RoleConflictPressure(TacticalBot):
    """Research-only disclosure/recantation stress using seat-local observations."""
    recant_role='wolf'
    def act(self,v):
        from arena_lab.tactical import Evidence
        e=Evidence(v,contextual=True)
        text=super().act(v)
        if v.action not in ('discuss','vote') or not v.choices:return text
        options=tuple(t for t in v.choices if t in SEATS and t!=v.seat)
        rivals=sorted(t for t in e.claimants('seer') if t in options and t!=e.mate)
        prior_claim=any(n.status=='discuss' and n.name==v.seat and n.round==1 and
                        re.match(r'(?:我是预言家|我[1-6]号，预言家)[。.]',n.message or '') for n in v.notices)
        bluffer=(v.role=='wolf' and (v.seat<e.mate if e.mate else True))
        if v.round==1:
            if v.action=='vote' and (v.role=='seer' or bluffer) and rivals:
                return self.pick(v,Counter(e.current.values()),rivals,'recant-pressure-rival')
            if v.action=='discuss' and v.role=='seer' and e.checks:
                target=next(iter(e.checks))
                side='狼人' if e.checks[target]=='wolf' else '好人'
                header=f'我{v.seat}，预言家。' if self.recant_role=='wolf' else '我是预言家。'
                t=self.pick(v,Counter(e.current.values()),rivals,'recant-pressure-rival') if rivals else self.pick(v,Counter(),options,'recant-pressure-seer')
                return header+f'昨晚验{target}'+('' if self.recant_role=='wolf' else '是')+f'{side}。我今天投{t}。'
            if v.action=='discuss' and bluffer:
                legal=[s for s in options if s!=e.mate]
                if legal:
                    gold=self.pick(v,Counter(),legal,'recant-pressure-gold')
                    t=self.pick(v,Counter(e.current.values()),rivals,'recant-pressure-rival') if rivals else self.pick(v,Counter(),legal,'recant-pressure-wolf')
                    return f'我是预言家。昨晚查验{gold}是好人。我今天投{t}。'
            if v.role=='villager' and self.recant_role=='villager' and self.style=='chaotic' and v.action=='discuss':
                t=self.pick(v,Counter(e.current.values()),options,'recant-pressure-villager')
                return f'我是预言家。昨晚查验{t}是好人。我今天投{t}。'
        if (v.round>=2 and v.action=='discuss' and prior_claim and v.role==self.recant_role):
            hit=re.findall(r'我今天投([1-6]号)',text or '')
            t=hit[-1] if hit and hit[-1] in options else None
            return '我是普通村民。结合公开实票继续判断。'+(f'我今天投{t}。' if t else '我暂时不定票。')
        return text

class TrueSourceConflictPressure(RoleConflictPressure):
    recant_role='seer'

class GoodBluffConflictPressure(RoleConflictPressure):
    recant_role='villager'

class SurvivingTrueSourcePressure(RoleConflictPressure):
    """Coverage-only: preserve publicly claimed seers through first ballot
    and second night, to exercise actual true-seer recantation.
    Uses own lawful observations, never the referee's hidden role table.
    This deliberately unusual opponent is not a calibrated field model.
    """
    recant_role='seer'
    def act(self,v):
        from arena_lab.tactical import Evidence
        e=Evidence(v,contextual=True)
        text=super().act(v)
        options=[t for t in v.choices if t in SEATS and t!=v.seat and t!=e.mate]
        claimed=set(e.claimants('seer'))|{n.name for n in v.notices if n.status=='discuss' and n.round==1 and re.match(r'(?:我是预言家|我[1-6]号，预言家)[。.]',n.message or '')}
        if v.round==1 and v.action=='vote':
            # Vote elsewhere while the competing claimants are still heard.
            others=[t for t in options if t not in claimed]
            if others:
                return self.pick(v,Counter(e.current.values()),others,'survival-pressure-ballot')
        if v.round==2 and v.role=='wolf' and v.action in ('skill','wolf_speech'):
            others=[t for t in options if t not in claimed]
            if others:
                proposed=next((t for t in reversed(e.private) if t in others),None)
                t=proposed or self.pick(v,Counter(),others,'survival-pressure-knife')
                return '今晚刀'+t+'。' if v.action=='wolf_speech' else t
        if v.round==2 and v.role=='witch' and v.action=='skill' and isinstance(text,str) and text.startswith('毒') and text[1:] in claimed:
            return '不使用'
        return text



class SoleSourcePressure(TacticalBot):
    """Coverage-only public skepticism and delayed disclosure.

    A single standard report is deliberately kept visible while other claim
    speech is withheld or compact. Bots may distrust a reported gold player
    on day one. On night two they may leave the disputed public source and
    report target alive to allow a later explanation. No role table, future
    ballot, candidate identity, or outcome is read. Both arms use this bot.
    """
    report_role='wolf'
    mate_gold=False

    @staticmethod
    def public_reports(v):
        reports=[]
        for n in v.notices:
            if n.status!='discuss' or n.round!=1 or n.name not in SEATS:
                continue
            m=re.match(r'^我是预言家。昨晚查验([1-6]号)是(好人|狼人)。',n.message or '')
            if m:
                reports.append((n.name,m[1],m[2]))
        return reports

    def act(self,v):
        from arena_lab.tactical import Evidence
        e=Evidence(v,contextual=True)
        normal=super().act(v)
        options=[t for t in v.choices if t in SEATS and t!=v.seat]
        if not options:
            # Do not introduce an additional report in a last word.
            if v.action=='discuss':return '遗言：请结合已公开报验和实际票型继续判断。'
            return normal
        reports=self.public_reports(v)
        active=[r for r in reports if r[0] in e.alive]
        golds={t for _,t,k in reports if k=='好人'}
        claimed={s for s,_,_ in reports}
        designated=(v.role==self.report_role and
                    (v.role!='wolf' or not e.mate or v.seat<e.mate))
        voteopts=[t for t in options if t!=e.mate]
        if not voteopts:voteopts=options
        focus=Counter(e.current.values())
        def choose(seq,purpose):
            return self.pick(v,focus,seq,purpose)
        if v.action=='discuss':
            hit=re.findall(r'我今天投([1-6]号)',normal or '')
            vote=hit[-1] if hit and hit[-1] in voteopts else choose(voteopts,'sole-public-plan')
            neutral=f'先核对已公开的发言和实票，我今天投{vote}。'
            if v.round==1 and designated:
                if v.role=='seer':
                    if not e.checks:return neutral
                    t,k=next(iter(e.checks.items()))
                    side='狼人' if k=='wolf' else '好人'
                elif v.role=='wolf' and self.mate_gold and e.mate in options:
                    t=e.mate;side='好人'
                else:
                    # Plausible bluff from the speaker's own legal options.
                    t=self.pick(v,Counter(),voteopts,'sole-report-target');side='好人'
                if t not in options:return neutral
                return f'我是预言家。昨晚查验{t}是{side}。'+neutral
            if v.round>=2 and any(s==v.seat for s,_,_ in reports):
                return '我是普通村民。结合公开实票继续判断。'+neutral
            if v.round==1 and v.role=='seer' and e.checks and self.report_role=='wolf':
                t,k=next(iter(e.checks.items()))
                side='狼人' if k=='wolf' else '好人'
                if t in options:return f'我{v.seat}，预言家。昨晚验{t}{side}。'+neutral
            return neutral
        if v.action=='vote' and v.round==1 and reports:
            # Different public views produce different lawful skeptical votes.
            # No attempt is made to force a tie or guarantee source survival.
            eligible=[t for t in voteopts if t in golds and t not in claimed]
            if eligible and self.draw(v,'sole-skeptic')<.34:
                return choose(eligible,'sole-skeptic-target')
            rest=[t for t in voteopts if t not in claimed and t not in golds]
            if rest:return choose(rest,'sole-other-target')
        if v.round==2 and v.role=='wolf' and v.action in ('skill','wolf_speech'):
            rest=[t for t in voteopts if t not in claimed and t not in golds]
            if rest:
                proposed=next((t for t in reversed(e.private) if t in rest),None)
                target=proposed or choose(rest,'sole-delay-knife')
                return '今晚刀'+target+'。' if v.action=='wolf_speech' else target
        if v.round==2 and v.role=='witch' and v.action=='skill' and isinstance(normal,str):
            if normal.startswith('毒') and normal[1:] in claimed|golds:
                return '不使用'
        return normal

class SoleMateSourcePressure(SoleSourcePressure):
    mate_gold=True

class SoleTrueSourcePressure(SoleSourcePressure):
    report_role='seer'

class SoleGoodSourcePressure(SoleSourcePressure):
    report_role='villager'



class SilentRivalPressure(SoleSourcePressure):
    """Coverage-only: seer withholds day-one claim; fake account is sole.
    The seer chooses only from own lawful public/private observations.
    """
    def act(self,v):
        text=super().act(v)
        if v.role=='seer' and v.action=='discuss' and v.round==1:
            hit=re.match(r'^我[1-6]号，预言家。昨晚验[1-6]号(?:好人|狼人)。',text or '')
            if hit:return text[hit.end():]
        return text

class SilentRivalMatePressure(SilentRivalPressure):
    mate_gold=True

