"""Local policy opponents and an adapter to David_Mattiness's Agent endpoint."""

from dataclasses import asdict, dataclass
import json
import random
import re
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from .game import Observation

PLAYER = re.compile(r"[1-6]号")
PUSH = re.compile(r"(?:倾向投|建议投|暂定投|今晚刀)\s*([1-6]号)")
CHECK = re.compile(r"([1-6]号)是(狼人|好人)")


@dataclass(frozen=True)
class Profile:
    follow: int = 1
    check: int = 3
    commitment: int = 2
    audit: int = 1
    poison: int = 5
    bluff: bool = False


PRESETS = {
    "baseline": Profile(),
    "aggressive": Profile(follow=2, check=2, commitment=0, audit=0, poison=3),
    "skeptical": Profile(follow=0, check=1, commitment=2, audit=2, poison=6),
    "bluff": Profile(follow=1, check=4, commitment=1, audit=1, poison=4, bluff=True),
    "holdout": Profile(follow=2, check=2, commitment=3, audit=2, poison=5, bluff=True),
}


class RuleBot:
    def __init__(self, profile, seed, seat):
        self.profile = profile
        self.rng = random.Random(f"{seed}:{seat}:bot")
        self.plans = {}

    def _pick(self, scores, choices):
        highest = max(scores.get(seat, 0) for seat in choices)
        return self.rng.choice([seat for seat in choices if scores.get(seat, 0) == highest])

    def _checks(self, view):
        if view.role != "seer":
            return {}
        checks = {}
        for notice in view.notices:
            check = CHECK.fullmatch(notice.message or "")
            if notice.status == "skill_result" and check:
                checks[check[1]] = check[2]
        return checks

    def _score(self, view):
        scores = {seat: 0 for seat in view.choices}
        checks = self._checks(view)
        own_side = view.role
        for seat in scores:
            if checks.get(seat) == "狼人":
                scores[seat] += 20
            elif checks.get(seat) == "好人":
                scores[seat] -= 20
        latest = {}
        for notice in view.notices:
            if notice.name == view.seat:
                continue
            text = notice.message or ""
            if notice.status == "discuss" and notice.round == view.round and notice.name:
                latest[notice.name] = text
            elif notice.status == "vote" and notice.name in scores:
                if text == view.seat or checks.get(text) == "好人":
                    scores[notice.name] += self.profile.audit
        for speaker, text in latest.items():
            push = PUSH.search(text)
            if push and push[1] in scores:
                scores[push[1]] += self.profile.follow
            if text.startswith("我是预言家"):
                if own_side == "seer" and speaker in scores:
                    scores[speaker] += self.profile.check
                claim = CHECK.search(text)
                if own_side not in ("seer", "wolf") and claim and claim[1] in scores:
                    scores[claim[1]] += self.profile.check if claim[2] == "狼人" else -self.profile.check
        return scores

    def act(self, view):
        checks = self._checks(view)
        if view.action == "discuss" and not view.choices:
            if view.role == "seer" and checks:
                return "我是预言家。" + "，".join(f"{seat}是{side}" for seat, side in checks.items()) + "。"
            return "请核对已公开的发言和票型。"

        if view.role == "wolf" and view.action in ("skill", "wolf_speech"):
            mate = next((PLAYER.search(event.message or "") for event in view.notices if event.status == "start"), None)
            blocked = {view.seat, mate[0] if mate else None}
            targets = tuple(seat for seat in view.choices if seat not in blocked)
            suggested = [PUSH.search(event.message or "") for event in view.notices
                         if event.status == "wolf_speech" and event.round == view.round]
            target = next((item[1] for item in reversed(suggested) if item and item[1] in targets), None)
            target = target or self._pick(self._score(view), targets)
            return f"今晚刀{target}。" if view.action == "wolf_speech" else target

        if view.action == "skill" and view.role == "seer":
            targets = tuple(seat for seat in view.choices if seat not in checks) or view.choices
            return self._pick(self._score(view), targets)

        if view.action == "skill" and view.role == "witch":
            saves = [option for option in view.choices if option.startswith("救")]
            if saves and (view.round == 1 or saves[0][1:] == view.seat):
                return saves[0]
            poisons = tuple(option[1:] for option in view.choices if option.startswith("毒"))
            if poisons:
                # Use seats rather than the wire strings as evidence keys.
                audit_view = Observation(view.seat, view.role, view.action, view.round,
                                         view.message, poisons, view.notices)
                scores = self._score(audit_view)
                target = self._pick(scores, poisons)
                if scores[target] >= self.profile.poison:
                    return "毒" + target
            return "不使用"

        choices = view.choices
        if view.role == "wolf":
            mate = next((PLAYER.search(event.message or "") for event in view.notices if event.status == "start"), None)
            choices = tuple(seat for seat in choices if not mate or seat != mate[0]) or choices
        scores = self._score(view)
        if view.action == "vote":
            planned = self.plans.get(view.round)
            if planned in choices:
                scores[planned] += self.profile.commitment
            return self._pick(scores, choices)

        target = self._pick(scores, choices)
        self.plans[view.round] = target
        if view.role == "seer" and checks:
            checked, side = next(reversed(checks.items()))
            if side == "狼人" or view.round >= 2:
                return f"我是预言家，昨晚查验{checked}，结果{checked}是{side}。今天建议投{target}。"
        if view.role == "wolf" and self.profile.bluff and view.round == 1:
            return f"我是预言家，昨晚查验{target}，结果{target}是狼人。今天建议投{target}。"
        return f"第{view.round}天我倾向投{target}，请补充能核对的发言和票型。"


class HttpSeat:
    """One local Agent service instance, used by one seat during a match."""
    def __init__(self, url, timeout):
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.cursor = 0
        self.initialized = False
        self.delivery_uncertain = False

    def _post(self, action, payload):
        request = Request(self.url + "/agent/" + action,
                          data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                          headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=self.timeout) as response:
                body = json.load(response)
        except HTTPError as exc:
            raise RuntimeError(f"{action} returned HTTP {exc.code}") from exc
        if not isinstance(body, dict) or body.get("success") is not True:
            raise RuntimeError(f"{action} did not report success")
        return body

    def flush_notices(self, role, notices):
        """Send this seat's outstanding notices in order; advance on acknowledgement."""
        if self.delivery_uncertain:
            raise RuntimeError("Prior notice acknowledgement uncertain; match must not be scored")
        try:
            if not self.initialized:
                self._post("init", {})
                self.initialized = True
            for notice in notices[self.cursor:]:
                self._post("perceive", {"role": role, **asdict(notice)})
                self.cursor += 1
        except (RuntimeError, OSError, ValueError):
            # A missing acknowledgement may mean the remote already applied
            # the notice. Do not silently retry a non-idempotent state update.
            self.delivery_uncertain = True
            raise

    def act(self, view):
        self.flush_notices(view.role, view.notices)
        return self._post("interact", {
            "role": view.role, "status": view.action, "round": view.round,
            "name": view.seat, "message": view.message,
        }).get("result")
