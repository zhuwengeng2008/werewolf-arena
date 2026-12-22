"""Witch role agent - fast, traceable decisions for the six-player competition.

No hidden/after-game roles are used.  Public seer claims are treated as claims,
not as moderator-certified facts.  This module deliberately avoids an LLM call
for voting and for night skills by default: a late correct action is still lost.
"""

import hashlib
import os
import re
import unicodedata
from collections import Counter
from threading import RLock

from agent_build_sdk.model.roles import ROLE_WITCH
from agent_build_sdk.model.werewolf_model import (
    AgentResp, AgentReq, STATUS_START, STATUS_VOTE_RESULT, STATUS_SKILL,
    STATUS_SKILL_RESULT, STATUS_NIGHT_INFO, STATUS_DISCUSS, STATUS_VOTE,
    STATUS_RESULT, STATUS_NIGHT,
)
from agent_build_sdk.utils.logger import logger
from agent_build_sdk.sdk.role_agent import BasicRoleAgent
from role_memory import isolate_memory
from prompt_runtime import format_prompt
from vote_utils import parse_vote_choices, filter_vote_choices, is_tied_vote_result, public_vote_intent
from public_evidence import (
    _extract_seer_claims, _is_self_seer, _is_self_witch, _is_seer_retraction,
    ballot_signals, closed_ballots,
)
from speech_utils import complete_speech
from good_coordination import PublicCouncil
from witch.prompt import DESC_PROMPT, VOTE_PROMPT, SKILL_PROMPT, GAME_RULE_PROMPT
from witch import medicine as strategic_medicine

_PLAYER = re.compile(r"[1-6]号")
_PLAYER_FULL = re.compile(r"^[1-6]号$")
_OUT_GROUP = re.compile(
    r"((?:[1-6]号\s*(?:[、，,和及与]\s*)?)+)(?:均|都|已|被投票)?出局"
)
_RESCUE_RECEIPT = re.compile(
    r"(?:女巫|你)?(?:使用解药)?(?:成功)?救(?:了|下)?([1-6]号)(?:成功|生效)?[。.!！]?"
)
_POISON_RECEIPT = re.compile(
    r"(?:女巫|你)?(?:使用毒药)?(?:成功)?毒(?:了|死)?([1-6]号)(?:成功|生效)?[。.!！]?"
)
_SKILL_FAILURE = re.compile(r"失败|拒绝|未成功|没有成功|没成功|不成功|无效|未生效|未救|无法|"
                            r"不能|未使用|没有使用|没使用|未确认|没有确认")
_RESCUE_PROTECTION = 1.5  # Above the 1.2 cap for weak public suspicion.
def _log(message, *args):
    # SDK logger can be Loguru (which does not interpolate '%' arguments).
    logger.warning(message % args if args else message)


def _normalize_speech(text):
    return unicodedata.normalize("NFKC", str(text or ""))



# Read only our *emitted* public speech here, not another player's report of it.
# This is a vote preference, NOT proof of the target's true alignment.  A
# credible independent check can still override the preference at vote time.
_VOTE_COMMIT_PATTERNS = (
    re.compile(
        r"(?:我(?:今天|本轮|这轮|现在|最终)?\s*(?:已经|决定|选择|准备|要|会|坚持|优先|倾向|改)?|"
        r"(?:今天|本轮|这轮|现在))\s*(?:今天|本轮|这轮|现在)?\s*(?:要|先|优先|集中|统一|明确|坚决|全票)?\s*"
        r"(?:票投给|投票给|投给|投票|投|出)\s*([1-6]号)"
    ),
    re.compile(
        r"(?:我\s*)?(?:强烈|明确|坚决|优先)?\s*(?:建议|主张|呼吁|要求|希望)"
        r"\s*(?:今天|本轮|这轮|现在|先|应该|必须|好人|大家|全部|一起|全员|统一|集中|全票|把票|票数|都|优先){0,6}"
        r"\s*(?:票投给|投票给|投给|投票|投|出)\s*([1-6]号)"
    ),
    re.compile(r"(?:今天|本轮|这轮|现在)?\s*(?:全票|集中票|统一票|主票|主推)\s*(?:投给|投|出|给|是)?\s*([1-6]号)"),
    re.compile(r"([1-6]号)\s*(?:是|作为)?\s*(?:今天|本轮|这轮)?\s*(?:的)?\s*(?:主票|主推)"),
)
_SUSPECT_AFTER = re.compile(
    r"(?:我(?:目前|现在|今天|更|最|比较|尤其|重点|优先|还是|也)?\s*)?"
    r"(?:怀疑|质疑|不信任|重点观察|重点盯|优先审视|警惕|看不透)\s*"
    r"((?:[1-6]号\s*(?:和|与|及|、|,|，)\s*){0,2}[1-6]号)"
)
_SUSPECT_BEFORE = re.compile(
    r"((?:[1-6]号\s*(?:和|与|及|、|,|，)\s*){0,2}[1-6]号)"
    r"(?:的(?:发言|票型|投票|逻辑|行为|态度|解释))?"
    r"\s*(?:嫌疑|狼面|可疑|值得怀疑|问题很大|有问题|异常)"
)
_PROTECTED = re.compile(
    r"([1-6]号)(?:(?![1-6]号)[^。！？!?；;\n]){0,42}?"
    r"(?:暂不视为铁狼|暂不认为是狼|暂不列入狼坑|相对可信|比较可信|更像好人|"
    r"暂(?:时)?排除|暂(?:时)?不怀疑|暂(?:时)?不投|先不投)"
)
_NEGATIVE_CUE = re.compile(r"(?:别|不要|不应|不该|不必|不建议|反对|避免|暂不|不能|无需|不想)")
_CONDITIONAL_CUE = re.compile(r"(?:如果|假设|假如|倘若|若|只要|除非|否则|万一)")
_REPORTED_CUE = re.compile(r"(?:[1-6]号|别人|他|她|对方)\s*(?:说|声称|表示|喊|建议|主张)")
_PAST_CUE = re.compile(r"(?:昨天|昨晚|上轮|上一轮|首轮|之前|前天|第[一二三四1234]轮)")


# Deliberately small, evaluable conditional grammar. It is an own-speech
# preference only, never a public check or a reason to poison someone.
_NO_SEER_PLAN = re.compile(
    r"(?:^|[,，])\s*(?:若|如果|假如)(?:无人|没有人)(?:明确)?(?:跳预言家|跳预|自称预言家|报验)"
    r"[,，]\s*我(?:会|就|将)?(?:优先|先)?(?:出|投票给|投给|投)\s*([1-6]号)"
    r"(?=$|[。.!！,，]|以|来|避免)"
)


def _conditional_no_seer_vote(raw):
    text = _normalize_speech(raw)
    # Quoted, attributed, withdrawn, or competing plans are not resolved.
    if re.search(r'[“”「」『』"\n]', text) or re.search(r"取消|撤回|改投|改票|转投|不再|不投|不出|不建议投|昨天|上轮|上一轮|前天|之前", text):
        return None
    matches = []
    parts = re.split(r"([。.!！?？])", text)
    for index in range(0, len(parts), 2):
        sentence = parts[index]
        if index+1 < len(parts) and parts[index+1] in ("?", "？"):
            continue
        for match in _NO_SEER_PLAN.finditer(sentence):
            prefix = sentence[:match.start()].replace("(若有)", "")
            if _REPORTED_CUE.search(prefix) or _CONDITIONAL_CUE.search(prefix):
                continue
            tail = sentence[match.end():]
            if re.search(r"或|还是|以及|[和与、,，]\s*[1-6]号|如果|除非|前提|若|才", tail):
                continue
            matches.append(match.group(1))
    if len(matches) != 1:
        return None
    # If another sentence contains a voting condition, do not choose between
    # competing conditions. The common parser handles unconditional plans.
    conditional_votes = re.findall(r"(?:若|如果|假如)[^。.!！?？]*?(?:投|出)\s*[1-6]号", text)
    return matches[0] if len(conditional_votes) == 1 else None


def _direct_speech_signals(raw):
    """Return (explicit main vote, weak suspects, tentative protections).

    Reject quoted, past-tense, hypothetical, negated and reported intentions.
    Do not extract a vote from merely mentioning another player's seat.
    """
    text = _normalize_speech(raw)
    best = public_vote_intent(text)
    fallback_vote = None
    suspects = []
    protected = []
    # Process independent sentences.  Later explicit commitments supersede
    # earlier statements, but a speculative/negative sentence cannot do so.
    for sentence in re.split(r"[。！？!?；;\n]", text):
        if not sentence.strip():
            continue
        fragments = []
        for pattern in _VOTE_COMMIT_PATTERNS:
            for match in pattern.finditer(sentence):
                target = match.group(1)
                pos = match.start()
                prefix = sentence[:pos]
                prior = prefix[-40:]
                current = sentence[max(0, pos - 12):match.end()]
                # Skip claims inside quotes and second-hand repetitions.
                if (prefix.count('“') > prefix.count('”') or
                        prefix.count('「') > prefix.count('」') or
                        prefix.count('"') % 2 or prefix.count("'") % 2):
                    continue
                if _REPORTED_CUE.search(prior) or _CONDITIONAL_CUE.search(prior):
                    continue
                if _PAST_CUE.search(prior[-18:]):
                    continue
                if _NEGATIVE_CUE.search(current) or _NEGATIVE_CUE.search(prior[-5:]):
                    continue
                # "4号或5号" is not a unique vote commitment.
                after = sentence[match.end():match.end() + 8]
                if re.match(r"\s*(?:或|或者|还是|与|和|、)\s*[1-6]号", after):
                    continue
                fragments.append((match.start(), target))
        if fragments:
            # Last explicit actionable phrase wins over older provisional ones.
            fallback_vote = max(fragments, key=lambda item: item[0])[1]
        for pattern in (_SUSPECT_AFTER, _SUSPECT_BEFORE):
            for match in pattern.finditer(sentence):
                prefix = sentence[:match.start()]
                local = sentence[max(0, match.start()-12):match.end()]
                if (_CONDITIONAL_CUE.search(prefix[-30:]) or
                        _REPORTED_CUE.search(prefix[-28:]) or
                        _NEGATIVE_CUE.search(local) or
                        prefix.count('“') > prefix.count('”')):
                    continue
                for target in _PLAYER.findall(match.group(1)):
                    if target not in suspects:
                        suspects.append(target)
        for match in _PROTECTED.finditer(sentence):
            prefix = sentence[:match.start()]
            if (_CONDITIONAL_CUE.search(prefix[-30:]) or
                    _REPORTED_CUE.search(prefix[-28:]) or
                    prefix.count('“') > prefix.count('”')):
                continue
            if match.group(1) not in protected:
                protected.append(match.group(1))
    return best or fallback_vote, tuple(suspects), tuple(protected)


# A drafting instruction is not a game statement. Require the entire narrow
# construction, including an explicit instruction not to reveal identity and
# an immediately following opinion verb. Quoted, attributed and conditional
# contexts are intentionally left to the pre-existing policy.
_PRIVATE_WITCH_DRAFT = re.compile(
    r"我\s*作为\s*女巫\s*(?:视角|身份)\s*[（(]\s*"
    r"(?:此处|这里|本段)?\s*(?:不透露|不暴露|不公开|不揭露)\s*(?:我的|自身)?身份"
    r"(?:\s*[,，、]\s*(?:仅|只)(?:以|从)\s*(?:逻辑|公开信息|公开证据)\s*(?:回应|分析|判断))?"
    r"\s*[）)]\s*[,，]?\s*(?=认为|判断|倾向)"
)


def _strip_private_witch_draft_note(text):
    if not isinstance(text, str) or not text:
        return text
    def replace(match):
        prefix = text[:match.start()]
        # Do not turn a quotation, another player's attribution, or a
        # hypothetical into our own assertion. Conservatively keep it.
        if any(prefix.count(a) > prefix.count(b) for a, b in
               (("“", "”"), ("「", "」"), ("『", "』"))):
            return match.group(0)
        if prefix.count('"') % 2:
            return match.group(0)
        sentence = re.split(r"[。！？!?；;\n]", prefix)[-1]
        if not re.fullmatch(r"\s*(?:(?:但是|但|不过|然而|因此|所以|同时|而)\s*[,，]?\s*)?", sentence):
            return match.group(0)
        return "我"
    # Apply only to this exact construction. Existing role guard remains
    # active after redaction, including when a separate leak also exists.
    return _PRIVATE_WITCH_DRAFT.sub(replace, text)


class WitchAgent(BasicRoleAgent):
    """Witch with idempotent medication and fast public-evidence-based voting."""

    def __init__(self, model_name):
        super().__init__(ROLE_WITCH, model_name=model_name)
        self.memory = isolate_memory(self.memory)
        self._state_lock = RLock()
        self._council = PublicCouncil("witch")
        self._skill_decisions = {}
        self._vote_decisions = {}
        self._speech_plans = {}  # round -> our actual emitted vote/suspicion
        self._game_epoch = 0   # disallow late speech from a previous game
        self._active_night_key = None
        self._night_without_round = 0
        self._medicine_status = {"antidote": "available", "poison": "available"}
        self._known_out = set()
        self._seer_claims = {}   # speaker -> {'checks': [...], 'round': int}
        self._witch_claims = set()
        self._public_pushes = []  # only players' own utterances, not moderator orders
        self._public_votes = []
        self._tied_vote_rounds = set()
        self._settled_vote_rounds = set()
        self._seer_retractions = set()
        self._confirmed_rescues = set()
        self._sync_medicine_flags()

    def _sync_medicine_flags(self):
        self.memory.set_variable("has_antidote", self._medicine_status["antidote"] == "available")
        self.memory.set_variable("has_poison", self._medicine_status["poison"] == "available")

    def _ensure_memory(self):
        if not self.memory.has_variable("name"):
            self.memory.set_variable("name", "")
            _log("[WITCH-STATE-MISSING] seat missing; state may have been reset")
        self._sync_medicine_flags()

    def _name(self):
        return str(self.memory.load_variable("name") or "")

    def _night_key(self, req):
        if req.round is not None:
            return "round:%s" % req.round
        if self._active_night_key is not None:
            return self._active_night_key
        _log("[WITCH-ROUND-MISSING] no night indicator; use one unknown-night key")
        return "round:unknown"

    @staticmethod
    def _killed_player(message):
        text = str(message or "")
        patterns = (
            r"(?:今晚|今夜|本夜)\s*([1-6]号)\s*(?:被杀|被刀|遭袭|被袭击)",
            r"(?:今晚|今夜|本夜)\s*(?:被杀|被刀|遭袭|被袭击)(?:的|的是)?\s*([1-6]号)",
            r"(?:今晚|今夜|本夜)?\s*(?:刀口|被袭击的玩家)\s*(?:是|为|[:：])\s*([1-6]号)",
        )
        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                return match.group(1)
        return None

    def _capture_out(self, text):
        for m in _OUT_GROUP.finditer(text):
            self._known_out.update(_PLAYER.findall(m.group(1)))
        if self._known_out:
            _log("[WITCH-OUT-PLAYERS] known_out=%s", sorted(self._known_out))

    def _capture_speech(self, speaker, raw, round_no):
        text = _normalize_speech(raw)
        if not _PLAYER_FULL.fullmatch(speaker):
            return
        if speaker == self._name():
            return
        direct = _is_self_seer(text, speaker)
        if _is_seer_retraction(text):
            self._seer_retractions.add(speaker)
        previous = self._seer_claims.get(speaker, {})
        claims = _extract_seer_claims(speaker, text, round_no,
                                      previously_claimed=previous.get("explicit", False))
        if (direct or claims) and speaker not in self._seer_retractions:
            item = self._seer_claims.setdefault(
                speaker, {"checks": [], "round": round_no, "explicit": False})
            item["explicit"] = item["explicit"] or direct
            for claim in claims:
                entry = claim["target"], claim["verdict"]
                if entry not in item["checks"]:
                    item["checks"].append(entry)
                    _log("[WITCH-SEER-CHECK] speaker=%s target=%s side=%s confidence=%s "
                         "source=%s system_verified=False", speaker, *entry,
                         claim["confidence"], claim["source"])
        if _is_self_witch(text, speaker):
            self._witch_claims.add(speaker)
            _log("[WITCH-COUNTERCLAIM] speaker=%s role=witch; own_role_is_witch=True", speaker)
        # Count only direct actionable preferences by this speaker, never an
        # attributed quote, hypothetical or vague "observe X" remark.  Each
        # speaker contributes at most one target per round (no volume bias).
        push, _, _ = _direct_speech_signals(text)
        if push and push != speaker and speaker != self._name():
            self._public_pushes = [row for row in self._public_pushes
                                   if not (row[0] == round_no and row[1] == speaker)]
            self._public_pushes.append((round_no, speaker, push))
            _log("[WITCH-PUBLIC-PUSH] speaker=%s target=%s (unverified public preference)",
                 speaker, push)
        self._public_pushes = self._public_pushes[-80:]

    def _seer_analysis(self):
        """Use own role as a trust anchor.  A seer 'checking' this witch as wolf is false."""
        me = self._name()
        false_seers = set()
        for speaker, info in self._seer_claims.items():
            verdicts = {}
            for target, side in info["checks"]:
                verdicts.setdefault(target, set()).add(side)
                if target == me and side == "狼人":
                    false_seers.add(speaker)
            if any(len(v) > 1 for v in verdicts.values()):
                false_seers.add(speaker)
        good_seers = [s for s, info in self._seer_claims.items()
                      if info["explicit"] and s not in false_seers | self._seer_retractions]
        unique = good_seers[0] if len(good_seers) == 1 else None
        return unique, false_seers, good_seers

    def _corroborated_seer_push(self, seer, target, round_no):
        """Cross-check today's recommendation against a published earlier ballot."""
        if (seer is None or type(round_no) is not int or not any(
                (rnd, speaker, choice) == (round_no, seer, target)
                for rnd, speaker, choice in self._public_pushes)):
            return None
        checks = self._seer_claims[seer]["checks"]
        if (target, "好人") in checks:
            return None
        ballots = closed_ballots(self._public_votes, self._settled_vote_rounds, round_no)
        previous_votes = {(rnd, voter): choice for rnd, voter, choice in ballots}
        called_wolves = {name for name, side in checks
                         if side == "狼人" and name in self._known_out and name != target}
        for (rnd, voter), choice in sorted(previous_votes.items(), reverse=True):
            if voter != target:
                continue
            for suspect in sorted(called_wolves):
                if (choice != suspect and previous_votes.get((rnd, suspect)) == choice
                        and previous_votes.get((rnd, seer)) == suspect):
                    return rnd, suspect, choice
        return None

    def _score_targets(self, choices, round_no=None, purpose="vote"):
        unique, false_seers, good_seers = self._seer_analysis()
        score = {p: 0.0 for p in choices}
        why = {p: [] for p in choices}
        for p in choices:
            if p in false_seers:
                score[p] += 11.0
                why[p].append("self_identity_contradiction")
            if p in self._witch_claims:
                score[p] += 10.0
                why[p].append("counterclaim_witch")
            if p in good_seers and p not in false_seers and self._seer_claims[p]["checks"]:
                score[p] -= 3.0 if unique else 1.0
                why[p].append("specific_seer_claim_protection_not_proof")
            for speaker in good_seers:
                if speaker == p:
                    continue
                claims = self._seer_claims[speaker]["checks"]
                for target, side in claims:
                    if target != p:
                        continue
                    if side == "狼人":
                        pts = 10.0 if speaker == unique else 2.0
                        # Being attacked is evidence of threat, not automatic proof.
                        if speaker == unique and speaker in self._confirmed_rescues:
                            pts += 1.5
                        score[p] += pts
                        why[p].append("seer_claim_wolf_by_%s" % speaker)
                    elif side == "好人":
                        score[p] -= 8.0 if speaker == unique else 2.0
                        why[p].append("seer_claim_good_by_%s" % speaker)
        # Mild corroboration from distinct speakers; never able to trump a check.
        for p in choices:
            speakers = {speaker for rnd, speaker, target in self._public_pushes
                        if rnd == round_no and target == p and speaker != self._name()}
            if speakers:
                score[p] += min(1.2, len(speakers) * 0.4)
                why[p].append("public_suspicion_%d_speakers" % len(speakers))
        if purpose == "vote":
            reporter, signals = self._ballot_evidence(choices, round_no, false_seers)
            if reporter and not self._seer_claims[reporter]["explicit"]:
                for target, side in self._seer_claims[reporter]["checks"]:
                    if target in score:
                        score[target] += -2.5 if side == "好人" else 2.0
                        why[target].append("implicit_check:" + reporter + ":" + side)
                if reporter in score:
                    score[reporter] -= 1.0
                    why[reporter].append("implicit_reporter_soft_protection")
            for target, signal in signals.items():
                score[target] += signal.weight
                why[target].append(signal.describe())
            endgame = self._endgame_stalemate_evidence(round_no, unique)
            if endgame and endgame[0] in score and endgame[0] not in self._confirmed_rescues:
                score[endgame[0]] += 2.0
                why[endgame[0]].append("prior_stalemate_corroborated_by_ballots")
            for target in choices:
                if target not in self._confirmed_rescues and self._corroborated_seer_push(unique, target, round_no):
                    score[target] += 2.0
                    why[target].append("seer_push_corroborated_by_prior_ballot")
            for target in self._confirmed_rescues.intersection(score):
                score[target] -= _RESCUE_PROTECTION
                why[target].append("confirmed_rescue_soft_protection")
            plan = self._speech_plans.get(round_no) if type(round_no) is int else None
            if plan:
                conditional = plan.get("if_no_seer")
                if (plan["target"] is None and conditional in score
                        and not self._seer_claims and not self._seer_retractions
                        and conditional not in self._confirmed_rescues):
                    score[conditional] += 2.0
                    why[conditional].append("conditional_own_plan_no_observed_seer")
                for target in plan["suspects"]:
                    if target in score and target != plan["target"] and target not in self._confirmed_rescues:
                        score[target] += 0.75
                        why[target].append("own_speech_suspicion_not_proof")
                for target in plan["protected"]:
                    if target in score and target != plan["target"]:
                        score[target] -= 1.5
                        why[target].append("own_speech_tentative_protection_not_proof")
                if plan["target"] in score and plan["target"] not in self._confirmed_rescues:
                    score[plan["target"]] += 4.0
                    why[plan["target"]].append("own_public_vote_commitment_not_proof")
        return score, why, unique

    def _ballot_evidence(self, choices, round_no, false_seers):
        active = {name: item for name, item in self._seer_claims.items()
                  if name not in false_seers | self._seer_retractions}
        if len(active) != 1:
            return None, {}
        reporter, info = next(iter(active.items()))
        if not info["checks"]:
            return None, {}
        good = {target for target, side in info["checks"] if side == "好人"}
        ballots = closed_ballots(self._public_votes, self._settled_vote_rounds, round_no)
        confidence = "explicit" if info["explicit"] else "implicit"
        return reporter, ballot_signals(ballots, choices, reporter, good, confidence, round_no)

    def _choose_from_evidence(self, allowed, round_no, purpose):
        if not allowed:
            return None, "no_legal_target", {}, {}
        scores, why, seer = self._score_targets(allowed, round_no, purpose)
        best_score = max(scores.values())
        leaders = [x for x in allowed if scores[x] == best_score]
        # Stable, round-specific tie-breaker.  No global 'first candidate' bias.
        key = "%s|%s|%s" % (self._name(), round_no, purpose)
        digest = int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:8], 16)
        target = sorted(leaders)[digest % len(leaders)]
        reason = ",".join(why[target]) if why[target] else (
            "tie_after_evidence_filter" if any(why.values()) else "neutral_tiebreak"
        )
        if purpose == "vote":
            council = self._council.snapshot(round_no, allowed)
            if council:
                lead, kind = council.witch_lead(target, scores, why)
                if lead:
                    target, reason = lead, "good_team_" + kind
                else:
                    # Equal positive evidence only, never a popularity-only vote.
                    grounded = [t for t in leaders if best_score > 0 and any(
                        not (v.startswith(('own_', 'public_suspicion_', 'conditional_own_'))
                             or 'protection' in v) for v in why[t])]
                    lead = council.rank(grounded, target)
                    if lead and lead != target:
                        target, reason = lead, "good_team_equal_evidence"
        return target, reason, scores, why

    def _stalemate_evidence(self, round_no, previous_alive, seer):
        """Find a suspect from a closed four-seat ballot and earlier public votes."""
        me = self._name()
        if (type(round_no) is not int or len(previous_alive) != 4
                or not {me, seer} <= previous_alive):
            return None
        previous_day = round_no - 1
        if previous_day not in self._tied_vote_rounds:
            return None
        ballots = closed_ballots(self._public_votes, self._settled_vote_rounds, round_no)
        votes = {speaker: target for rnd, speaker, target in ballots if rnd == previous_day}
        target = votes.get(me)
        if (votes.keys() != previous_alive or target not in previous_alive - {me, seer}
                or votes.get(seer) != target or votes.get(target) != me
                or Counter(votes.values()) != {me: 2, target: 2}):
            return None
        evidence = self._corroborated_seer_push(seer, target, previous_day)
        return (target, *evidence) if evidence else None

    def _endgame_stalemate_evidence(self, round_no, seer):
        alive = {f"{i}号" for i in range(1, 7)} - self._known_out
        if len(alive) != 3 or seer not in self._known_out:
            return None
        return self._stalemate_evidence(round_no, alive | {seer}, seer)

    def suggest_vote_fallback(self, allowed, round_no=None):
        """For app.py if the SDK raises or unexpectedly returns an empty action."""
        with self._state_lock:
            self._ensure_memory()
            legal = [x for x in allowed if x != self._name() and x not in self._known_out]
            target, reason, scores, _ = self._choose_from_evidence(legal, round_no, "vote")
            _log("[WITCH-HTTP-FALLBACK] choice=%s reason=%s scores=%s", target, reason, scores)
            return target

    def _normalize_skill(self, raw, message):
        action = re.sub(r"\s+", "", raw) if isinstance(raw, str) else ""
        action = action.strip("`。.!！")
        if action == "不使用":
            return "不使用", None
        m = re.fullmatch(r"(救|毒)([1-6]号)", action)
        if not m:
            _log("[WITCH-SKILL-INVALID] malformed=%r", str(raw)[:90])
            return "不使用", None
        verb, target = m.groups()
        if verb == "救":
            knife = self._killed_player(message)
            if (self._medicine_status["antidote"] != "available" or
                    not knife or target != knife):
                _log("[WITCH-SKILL-INVALID] rescue=%s knife=%s", target, knife)
                return "不使用", None
            return action, "antidote"
        if (self._medicine_status["poison"] != "available" or
                target == self._name() or target in self._known_out):
            _log("[WITCH-SKILL-INVALID] poison_target=%s medicine=%s out=%s",
                 target, self._medicine_status["poison"], sorted(self._known_out))
            return "不使用", None
        return action, "poison"

    def _reconcile_skill_receipt(self, req):
        text = str(req.message or "").strip()
        key = self._night_key(req)
        decision = self._skill_decisions.get(key)
        if not decision or not decision["medicine"] or decision["receipt"] in {"not_spent", "effect_confirmed"}:
            return
        medicine = decision["medicine"]
        if not text:
            _log("[WITCH-SKILL-ACK-UNKNOWN] key=%s message=None; remains reserved", key)
            return
        normalized = re.sub(r"[\s【】\[\]()]", "", _normalize_speech(text))
        cn = "解药" if medicine == "antidote" else "毒药"
        target = decision["action"][1:]
        mentioned = set(_PLAYER.findall(normalized))
        receipt_name = _normalize_speech(req.name).strip()
        if _PLAYER_FULL.fullmatch(receipt_name) and receipt_name != self._name():
            mentioned.add(receipt_name)
        if mentioned - {target}:
            _log("[WITCH-SKILL-ACK-MISMATCH] key=%s expected=%s", key, target)
            return
        if any(s in normalized for s in (cn + "未消耗", "未消耗" + cn, cn + "没有消耗")):
            if decision["receipt"] == "pending":
                self._medicine_status[medicine] = "available"
                decision["receipt"] = "not_spent"
        elif not _SKILL_FAILURE.search(normalized):
            rescue_match = medicine == "antidote" and _RESCUE_RECEIPT.fullmatch(normalized)
            succeeded = any(s in normalized for s in (
                cn + "使用成功", "成功使用" + cn, cn + "已生效", decision["action"] + "成功"
            ))
            poison_match = medicine == "poison" and _POISON_RECEIPT.fullmatch(normalized)
            if rescue_match or poison_match or succeeded:
                self._medicine_status[medicine] = "confirmed"
                decision["receipt"] = "effect_confirmed"
                if medicine == "antidote":
                    self._confirmed_rescues.add(target)
                    _log("[WITCH-RESCUE-CONFIRMED] key=%s target=%s", key, target)
            elif cn + "已使用" in normalized or cn + "已消耗" in normalized:
                self._medicine_status[medicine] = "confirmed"
                decision["receipt"] = "confirmed"
        if decision["receipt"] == "pending":
            _log("[WITCH-SKILL-ACK-UNKNOWN] key=%s text=%r", key, text[:100])
        self._sync_medicine_flags()

    def perceive(self, req=AgentReq):
        with self._state_lock:
            self._ensure_memory()
            status = req.status
            self._council.ingest(req)
            if status == STATUS_START:
                self.memory.clear()
                self.memory.set_variable("name", req.name if _PLAYER_FULL.fullmatch(str(req.name or "")) else "")
                self._skill_decisions.clear()
                self._vote_decisions.clear()
                self._speech_plans.clear()
                self._game_epoch += 1
                self._active_night_key = None
                self._night_without_round = 0
                self._medicine_status = {"antidote": "available", "poison": "available"}
                self._known_out.clear()
                self._seer_claims.clear()
                self._witch_claims.clear()
                self._public_pushes.clear()
                self._public_votes.clear()
                self._tied_vote_rounds.clear()
                self._settled_vote_rounds.clear()
                self._seer_retractions.clear()
                self._confirmed_rescues.clear()
                self._sync_medicine_flags()
                self.memory.append_history(GAME_RULE_PROMPT)
                self.memory.append_history("[可信主持人消息] 本局你的身份是女巫。")
                _log("[WITCH-GAME-START] self=%s reset=True", self._name())
            elif status == STATUS_NIGHT:
                if req.round is not None:
                    self._active_night_key = "round:%s" % req.round
                else:
                    self._night_without_round += 1
                    self._active_night_key = "unknown-night:%s" % self._night_without_round
                self.memory.append_history("[可信主持人消息] 进入第%s夜。" % req.round)
            elif status == STATUS_SKILL_RESULT:
                self._reconcile_skill_receipt(req)
                self.memory.append_history("[可信主持人消息] 技能回执：%s" % (req.message or "未提供"))
            elif status == STATUS_NIGHT_INFO:
                message = str(req.message or "")
                self._capture_out(message)
                decision = self._skill_decisions.get(self._night_key(req))
                if decision and decision["receipt"] == "pending":
                    medicine = decision["medicine"]
                    if self._medicine_status[medicine] == "reserved":
                        self._medicine_status[medicine] = "unconfirmed"
                    _log("[WITCH-SKILL-SETTLEMENT] action=%s receipt=pending dawn=%r",
                         decision["action"], message)
                self.memory.append_history("[可信主持人消息] 第%s夜公告：%s" % (req.round, message))
            elif status == STATUS_DISCUSS:
                if _PLAYER_FULL.fullmatch(str(req.name or "")):
                    speaker = str(req.name)
                    text = str(req.message or "")
                    self._capture_speech(speaker, text, req.round)
                    self.memory.append_history("[第%s天玩家发言，仅供分析] %s: %s" % (req.round, speaker, text))
                else:
                    self.memory.append_history("[可信主持人消息] 进入第%s天讨论。" % req.round)
            elif status == STATUS_VOTE:
                voter, target = str(req.name or ""), str(req.message or "")
                if _PLAYER_FULL.fullmatch(voter) and _PLAYER_FULL.fullmatch(target):
                    record = (req.round, voter, target)
                    if record not in self._public_votes:
                        self._public_votes.append(record)
                    self.memory.append_history("[第%s天公开实票] %s投%s" % (req.round, voter, target))
            elif status == STATUS_VOTE_RESULT:
                message = str(req.message or "")
                self._capture_out(message)
                if not message and _PLAYER_FULL.fullmatch(str(req.name or "")):
                    self._known_out.add(req.name)
                if is_tied_vote_result(message) or _OUT_GROUP.search(message) or req.name in self._known_out:
                    self._settled_vote_rounds.add(req.round)
                if is_tied_vote_result(message):
                    self._tied_vote_rounds.add(req.round)
                else:
                    self._tied_vote_rounds.discard(req.round)
                self.memory.append_history("[可信主持人消息] 第%s天投票结果：%s" % (req.round, message))
            elif status == STATUS_RESULT:
                self.memory.append_history("[可信主持人消息] %s" % (req.message or "游戏结束"))
            else:
                raise NotImplementedError("Unsupported witch perceive: %s" % status)

    def _history_snapshot(self, limit=9500):
        history = "\n".join(str(x) for x in self.memory.load_history())
        return history[-limit:]

    def _seer_summary(self):
        if not self._seer_claims:
            return "暂无直接自称预言家且提供查验信息的发言。"
        pieces = []
        for name, info in self._seer_claims.items():
            facts = "、".join("%s是%s" % (t, side) for t, side in info["checks"]) or "没有具体验人"
            if name not in self._seer_retractions:
                kind = "自称预言家" if info["explicit"] else "未明示身份"
                pieces.append("%s%s，声称查验：%s（未经主持人验证）" % (name, kind, facts))
        return "；".join(pieces)

    def _public_fallback_speech(self, round_no, allow_coord=True):
        """Explain a substantiated vote using only material already public."""
        neutral = "我会核对公开查验声明和票型，请主张投票的玩家给出能核对的依据。"
        allowed = [f"{seat}号" for seat in range(1, 7)
                   if f"{seat}号" != self._name() and f"{seat}号" not in self._known_out]
        scores, _, seer = self._score_targets(allowed, round_no)
        if not scores:
            return neutral
        target = max(scores, key=scores.get)
        council = self._council.snapshot(round_no, allowed) if allow_coord else None
        if council:
            _, why, _ = self._score_targets(allowed, round_no)
            text = council.witch_speech(target, scores, why)
            if text:
                return text
        other_score = max((score for name, score in scores.items() if name != target), default=0)
        if scores[target] - other_score < 1.0:
            return neutral
        if seer and (target, "狼人") in self._seer_claims[seer]["checks"]:
            return (f"{seer}自称预言家并报验{target}是狼人。这条查验尚未证实，"
                    f"我今天先投{target}，请{target}回应；有更强的反证再改票。")
        evidence = self._corroborated_seer_push(seer, target, round_no)
        if evidence:
            rnd, suspect, ballot = evidence
            return (f"{seer}本轮建议投{target}。公开票型显示，第{rnd}天{target}和被{seer}报查杀的"
                    f"{suspect}都投了{ballot}。这是票型推断。我今天先投{target}，有反证再改。")
        _, false_seers, _ = self._seer_analysis()
        _, signals = self._ballot_evidence(allowed, round_no, false_seers)
        if target in signals:
            return signals[target].describe() + f"我今天先投{target}，请他解释这张票。"
        return neutral

    def _endgame_speech(self, round_no):
        seer, _, _ = self._seer_analysis()
        evidence = self._endgame_stalemate_evidence(round_no, seer)
        if not evidence:
            return None
        target, earlier_round, suspect, ballot = evidence
        choices = [f"{i}号" for i in range(1, 7)
                   if f"{i}号" != self._name() and f"{i}号" not in self._known_out]
        scores, _, _ = self._score_targets(choices, round_no)
        if scores[target] - max(score for player, score in scores.items() if player != target) < 1.0:
            return None
        return (f"上一轮实际票型里，{seer}和我投{target}，{target}投我，结果2比2平票。"
                f"第{earlier_round}轮，{target}和被{seer}报查杀的{suspect}都投了{ballot}。"
                f"这条查验是玩家声明，结合实票，我今天先投{target}。")

    def _decide_vote_locked(self, req):
        self._ensure_memory()
        legal = [x for x in filter_vote_choices(parse_vote_choices(req.message or ""), self._name())
                 if x not in self._known_out]
        if not legal:
            _log("[WITCH-VOTE-NO-CHOICES] self=%s official=%r", self._name(), req.message)
            return AgentResp(success=False, result=None, errMsg="No safe vote candidate")
        key = (str(req.round), tuple(sorted(legal)))
        if key in self._vote_decisions:
            cached = self._vote_decisions[key]
            _log("[WITCH-VOTE-CACHE] round=%s choice=%s", req.round, cached)
            return AgentResp(success=True, result=cached, errMsg=None)
        choice, reason, scores, reasons = self._choose_from_evidence(legal, req.round, "vote")
        # The fast path avoids waits exceeding the official time limit.
        self._vote_decisions[key] = choice
        plan = self._speech_plans.get(req.round)
        if plan and plan["target"]:
            _log("[WITCH-VOTE-CONSISTENCY] round=%s stated=%s final=%s aligned=%s "
                 "reason=%s", req.round, plan["target"], choice,
                 plan["target"] == choice, reason)
        _log("[WITCH-VOTE-FAST] round=%s choice=%s reason=%s scores=%s reasons=%s seers=%s",
             req.round, choice, reason, scores, reasons, self._seer_summary()[:180])
        return AgentResp(success=True, result=choice, errMsg=None)

    def _skill_inventory(self, message, key):
        """Use an explicit legal inventory marker only from the host's skill request."""
        available = set()
        text = _normalize_speech(message)
        for medicine, label in (("antidote", "解药"), ("poison", "毒药")):
            states = set(re.findall(
                rf"(?:^|[,。;、\s]){label}\s*:?\s*(不可用|可用)(?=$|[,。;、\s])", text))
            if states == {"可用"} and self._medicine_status[medicine] == "unconfirmed":
                # The prior dawn closed before a usage receipt arrived. An
                # explicit fresh availability notice releases that reservation.
                for old_key, decision in self._skill_decisions.items():
                    if (old_key != key and decision["medicine"] == medicine
                            and decision["receipt"] == "pending"):
                        decision["receipt"] = "not_spent"
                self._medicine_status[medicine] = "available"
                _log("[WITCH-INVENTORY-REOPEN] key=%s medicine=%s", key, medicine)
            if self._medicine_status[medicine] == "available" and "不可用" not in states:
                available.add(medicine)
        return available

    def _decide_skill_locked(self, req):
        self._ensure_memory()
        key = self._night_key(req)
        cached = self._skill_decisions.get(key)
        if cached is not None:
            if cached["request_message"] != str(req.message or ""):
                _log("[WITCH-SKILL-RETRY-MISMATCH] key=%s; return original choice", key)
            _log("[WITCH-SKILL-CACHE] key=%s action=%s", key, cached["action"])
            return AgentResp(success=True, result=cached["action"], errMsg=None)
        inventory = self._skill_inventory(req.message, key)
        knife = self._killed_player(req.message)
        me = self._name()
        unique, _, _ = self._seer_analysis()
        # The game allows only one witch action per night: consider rescue first
        # only if the threatened player is a credible protected seer, or at the
        # opening night when no meaningful public evidence exists.
        action = "不使用"
        reason = "no_confident_action"
        if "antidote" in inventory and knife:
            if unique == knife and self._seer_claims[unique]["checks"]:
                action, reason = "救" + knife, "save_sole_seer_claimant"
            elif not self._seer_claims and not self._public_votes:
                action, reason = "救" + knife, "early_night_rescue"
        if action == "不使用" and "poison" in inventory:
            alive = {f"{i}号" for i in range(1, 7)} - self._known_out
            choices = sorted(alive - {me, knife})
            target, score_reason, scores, _ = self._choose_from_evidence(choices, req.round, "poison")
            if target and scores[target] >= 8.0:
                action, reason = "毒" + target, score_reason
            elif "antidote" not in inventory:
                evidence = self._stalemate_evidence(req.round, alive, unique)
                if evidence and evidence[0] in choices and evidence[0] not in self._confirmed_rescues:
                    action, reason = "毒" + evidence[0], "four_player_stalemate_with_corroborated_ballots"
        if strategic_medicine.enabled() and action == "不使用":
            night = strategic_medicine.snapshot(self._council.journal, me, req.round, self._known_out)
            if night is not None:
                legal = sorted(night.alive - {me, knife})
                poison_scores, _, _ = self._score_targets(legal, req.round, "poison")
                proposal = strategic_medicine.choose(night, action, inventory, knife, poison_scores,
                                                     confirmed_rescues=self._confirmed_rescues)
                if proposal:
                    action, reason = proposal
        action, medicine = self._normalize_skill(action, req.message)
        self._skill_decisions[key] = {
            "action": action, "medicine": medicine,
            "request_message": str(req.message or ""),
            "receipt": "pending" if medicine else "none",
        }
        if medicine is not None:
            self._medicine_status[medicine] = "reserved"
            self.memory.append_history("[本机决策，不代表已生效] 今晚提交：%s" % action)
        self._sync_medicine_flags()
        _log("[WITCH-SKILL-FAST] key=%s action=%s reason=%s knife=%s medicine=%s",
             key, action, reason, knife, dict(self._medicine_status))
        return AgentResp(success=True, result=action, errMsg=None)

    def interact(self, req=AgentReq) -> AgentResp:
        if req.status == STATUS_VOTE:
            with self._state_lock:
                return self._decide_vote_locked(req)
        if req.status == STATUS_SKILL:
            with self._state_lock:
                return self._decide_skill_locked(req)
        if req.status != STATUS_DISCUSS:
            raise NotImplementedError("Unsupported witch interact: %s" % req.status)

        # Snapshot under lock, but do NOT hold a game-state lock for a slow LLM.
        with self._state_lock:
            self._ensure_memory()
            speech_epoch = self._game_epoch
            result = self._endgame_speech(req.round)
            last_words = any(t in str(req.message or "") for t in ("遗言", "你已经出局", "最后的发言"))
            council = None if last_words else self._council.snapshot(req.round)
            prompt_vars = {
                "name": self._name(),
                "round_no": req.round if type(req.round) is int else "未知",
                "skill_info": "毒药%s，解药%s" % (
                    "可用" if self._medicine_status["poison"] == "available" else "不可用",
                    "可用" if self._medicine_status["antidote"] == "available" else "不可用",
                ),
                "history": self._history_snapshot(),
                "seer_summary": self._seer_summary(),
            }
        model_generated = not bool(result)
        if result:
            _log("[WITCH-DISCUSS-ENDGAME] round=%s public_ballots=True", req.round)
        else:
            try:
                prompt = format_prompt(DESC_PROMPT, prompt_vars)
                if council:
                    prompt += "\n【公开证据与归票辅助】" + council.context()
                result = self.llm_caller(prompt)
            except Exception as e:
                _log("[WITCH-DISCUSS-LLM-ERROR] %s", type(e).__name__)
                result = ""
        result = complete_speech(result, 220)
        # Redact only a first-person private-role drafting note immediately
        # followed by the actual public opinion. Keep that opinion and all
        # other public evidence intact (no broad speech rewrite).
        if model_generated:
            result = _strip_private_witch_draft_note(result)
        # A second line of defense: a sleepy model must not involuntarily
        # reveal this player's private role or a secret medication target.
        if re.search(
            r"(?:我是\s*(?:[1-6]号)?女巫|我(?:昨晚|今晚|今夜)?\s*(?:救了|救过|毒了)|"
            r"我(?:有|还剩)\s*[一1]瓶\s*(?:毒药|解药)|我的身份是女巫)",
            result
        ):
            _log("[WITCH-DISCUSS-ROLE-GUARD] blocked unintended role/medicine disclosure")
            result = ""
        with self._state_lock:
            if speech_epoch != self._game_epoch:
                return AgentResp(success=False, result=None, errMsg="Game changed while speaking")
            if not result:
                result = self._public_fallback_speech(req.round, allow_coord=not last_words)
                _log("[WITCH-DISCUSS-FALLBACK] round=%s chars=%d", req.round, len(result))
            council = None if last_words else self._council.snapshot(req.round)
            if council:
                stated = public_vote_intent(result, round_no=req.round)
                if stated:
                    allowed = list(set(council.board.alive)-{self._name()})
                    choice, _, scores, reasons = self._choose_from_evidence(sorted(allowed), req.round, "vote")
                    # Only append support to an evidence-led, aligned proposal.
                    if choice == stated and scores[choice] > 0 and any(
                            not r.startswith(('own_', 'public_suspicion_', 'conditional_own_')) and 'protection' not in r
                            for r in reasons[choice]):
                        result = council.appeal(result, stated)
            submitted = any(key[0] == str(req.round) for key in self._vote_decisions)
            if type(req.round) is int and not submitted:
                stated, suspects, protected = _direct_speech_signals(result)
                self._speech_plans[req.round] = {
                    "target": stated if stated != self._name() else None,
                    "if_no_seer": _conditional_no_seer_vote(result),
                    "suspects": tuple(t for t in suspects if t != self._name()),
                    "protected": tuple(t for t in protected if t != self._name()),
                }
                # Only four day rounds exist; bound memory even under retries.
                self._speech_plans = dict(sorted(self._speech_plans.items())[-4:])
                _log("[WITCH-SPEECH-PLAN] round=%s main=%s suspects=%s protected=%s",
                     req.round, self._speech_plans[req.round]["target"], suspects, protected)
            _log("[WITCH-DISCUSS] chars=%d seer_claims=%d", len(result), len(self._seer_claims))
        return AgentResp(success=True, result=result, errMsg=None)
