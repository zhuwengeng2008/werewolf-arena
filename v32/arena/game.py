"""Deterministic referee and immutable per-seat observations."""

from collections import Counter
from dataclasses import asdict, dataclass
import random
from typing import Dict, Optional, Protocol, Tuple

SEATS = tuple(f"{n}号" for n in range(1, 7))
ROLES = ("wolf", "wolf", "villager", "villager", "seer", "witch")
MAX_ROUNDS = 4


@dataclass(frozen=True)
class Notice:
    status: str
    round: int
    name: Optional[str] = None
    message: Optional[str] = None


@dataclass(frozen=True)
class Observation:
    seat: str
    role: str
    action: str
    round: int
    message: Optional[str]
    choices: Tuple[str, ...]
    notices: Tuple[Notice, ...]


class Player(Protocol):
    def act(self, view: Observation) -> Optional[str]:
        ...


def faction(role):
    return "wolf" if role == "wolf" else "good"


def dealt_roles(seed):
    deck = list(ROLES)
    random.Random(seed).shuffle(deck)
    return dict(zip(SEATS, deck))


def terminal(roles, alive):
    wolves = sum(roles[seat] == "wolf" for seat in alive)
    if wolves == 0:
        return "good"
    if wolves >= len(alive) - wolves:
        return "wolf"
    return None


def plurality(votes):
    ranked = Counter(target for target in votes if target is not None).most_common(2)
    if ranked and (len(ranked) == 1 or ranked[0][1] > ranked[1][1]):
        return ranked[0][0]
    return None


class NoticeDeliveryError(RuntimeError):
    """Terminal notice delivery failed; do not count this match as validated."""


class Referee:
    def __init__(self, seed: int, players: Dict[str, Player], record=False):
        if set(players) != set(SEATS):
            raise ValueError("Exactly six seat keys are required")
        self.seed = seed
        self.roles = dealt_roles(seed)
        self.players = players
        self.alive = set(SEATS)
        self.inboxes = {seat: [] for seat in SEATS}
        self.events = [] if record else None
        self.round = 1
        self.antidote = True
        self.poison = True
        self.actions = Counter()
        self.invalid = Counter()

    def _choice(self, options, purpose):
        return random.Random(f"{self.seed}:{self.round}:{purpose}").choice(options)

    def _send(self, status, name=None, message=None, recipients=SEATS):
        notice = Notice(status, self.round, name, message)
        for seat in recipients:
            self.inboxes[seat].append(notice)
        if self.events is not None:
            self.events.append({"event": "notice", **asdict(notice), "recipients": list(recipients)})

    def _ask(self, seat, action, choices=(), message=None, audience=None):
        choices = tuple(choices)
        view = Observation(seat, self.roles[seat], action, self.round, message,
                           choices, tuple(self.inboxes[seat]))
        self.actions[seat] += 1
        error = None
        try:
            raw = self.players[seat].act(view)
        except (RuntimeError, OSError, ValueError) as exc:
            raw = None
            error = type(exc).__name__
        raw = raw.strip() if isinstance(raw, str) else None
        if action in ("discuss", "wolf_speech"):
            result = raw[:240] if raw else None
        else:
            result = raw if raw in choices else None
        if result is None:
            self.invalid[seat] += 1
        if self.events is not None:
            self.events.append({
                "event": "action", "round": self.round, "seat": seat,
                "phase": action, "choices": list(choices), "result": result,
                "submitted": raw[:1000] if raw else None,
                "valid": result is not None, "error": error, "audience": audience or [seat],
            })
        return result

    def _night(self):
        self._send("night")
        living = tuple(sorted(self.alive))
        wolves = tuple(seat for seat in living if self.roles[seat] == "wolf")
        initiator = self._choice(wolves, "wolf_lead")
        if len(wolves) == 2:
            partner = next(seat for seat in wolves if seat != initiator)
            for speaker, listener in ((initiator, partner), (partner, initiator)):
                text = self._ask(speaker, "wolf_speech", living, audience=list(wolves))
                if text:
                    self._send("wolf_speech", speaker, text, (listener,))
        # Collect both targets before sending either player the settled target.
        knives = {seat: self._ask(seat, "skill", living, ",".join(living)) for seat in wolves}
        knife = knives[initiator]
        if knife:
            self._send("skill_result", knife, recipients=wolves)
        deaths = {knife} if knife else set()

        witch = next((seat for seat in living if self.roles[seat] == "witch"), None)
        if witch:
            options = ["不使用"]
            if self.antidote and knife:
                options.append("救" + knife)
            if self.poison:
                options.extend("毒" + seat for seat in living if seat != witch)
            clue = f"今晚{knife}被杀" if self.antidote and knife else "未提供刀口"
            message = (f"{clue}，解药{'可用' if self.antidote else '不可用'}，"
                       f"毒药{'可用' if self.poison else '不可用'}。")
            action = self._ask(witch, "skill", options, message)
            if action and action.startswith("救"):
                self.antidote = False
                deaths.remove(action[1:])
                self._send("skill_result", message="女巫救了" + action[1:], recipients=(witch,))
            elif action and action.startswith("毒"):
                self.poison = False
                deaths.add(action[1:])
                self._send("skill_result", message="女巫毒了" + action[1:], recipients=(witch,))

        seer = next((seat for seat in living if self.roles[seat] == "seer"), None)
        if seer:
            options = tuple(seat for seat in living if seat != seer)
            target = self._ask(seer, "skill", options, ",".join(options))
            if target:
                side = "狼人" if self.roles[target] == "wolf" else "好人"
                self._send("skill_result", target, f"{target}是{side}", (seer,))

        self.alive.difference_update(deaths)
        announcement = "昨晚" + "、".join(sorted(deaths)) + "出局" if deaths else "平安夜"
        self._send("night_info", message=announcement)
        return deaths

    def _speech(self, seat, last_words=False):
        message = "你已经出局，请发表最后的遗言" if last_words else None
        choices = () if last_words else tuple(sorted(self.alive - {seat}))
        text = self._ask(seat, "discuss", choices, message, list(SEATS))
        if text:
            self._send("discuss", seat, text)

    def _day(self, deaths):
        living = tuple(sorted(self.alive))
        self._send("discuss")
        if deaths:
            start = SEATS.index(max(deaths))
        else:
            start = SEATS.index(self._choice(living, "public_first"))
        for seat in SEATS[start:] + SEATS[:start]:
            if seat in self.alive:
                self._speech(seat)
        # Collect before publishing so every voter gets the same prior ballots.
        votes = {}
        for seat in living:
            choices = tuple(target for target in living if target != seat)
            votes[seat] = self._ask(seat, "vote", choices, ",".join(choices))
        for seat, target in votes.items():
            if target:
                self._send("vote", seat, target)
        eliminated = plurality(votes.values())
        if eliminated:
            self.alive.remove(eliminated)
            self._send("vote_result", eliminated, f"{eliminated}被投票出局")
            self._speech(eliminated, last_words=True)
        else:
            self._send("vote_result", message="平票，无人出局" if any(votes.values()) else "无人出局")

    def _flush_terminal(self):
        failures = []
        for seat in SEATS:
            flush = getattr(self.players[seat], "flush_notices", None)
            if not callable(flush):
                continue
            try:
                flush(self.roles[seat], tuple(self.inboxes[seat]))
            except (RuntimeError, OSError, ValueError) as exc:
                failures.append(f"{seat}: {type(exc).__name__}")
        if failures:
            raise NoticeDeliveryError("Terminal notice delivery failed: " + "; ".join(failures))

    def run(self):
        for seat in SEATS:
            mate = next((other for other in SEATS if other != seat and self.roles[other] == "wolf"), None)
            start_message = f"你的队友是{mate}" if self.roles[seat] == "wolf" else None
            self._send("start", seat, start_message, (seat,))
        reason = "round_limit"
        for day in range(1, MAX_ROUNDS + 1):
            self.round = day
            deaths = self._night()
            winner = terminal(self.roles, self.alive)
            if winner:
                reason = "night"
                break
            if day == 1:
                for seat in sorted(deaths):
                    self._speech(seat, last_words=True)
            self._day(deaths)
            winner = terminal(self.roles, self.alive)
            if winner:
                reason = "vote"
                break
        winner = winner or "wolf"
        self._send("result", message=("狼人阵营获胜" if winner == "wolf" else "好人阵营获胜"))
        self._flush_terminal()
        return {
            "seed": self.seed, "winner": winner, "reason": reason, "rounds": self.round,
            "roles": dict(self.roles), "survivors": sorted(self.alive),
            "actions": dict(self.actions), "invalid": dict(self.invalid), "events": self.events,
        }
