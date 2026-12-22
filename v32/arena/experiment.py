"""Cross-play evaluation and a fixed-seed search over rule policies."""

from collections import defaultdict
from dataclasses import asdict
from itertools import product
import random
from statistics import mean

from .bots import HttpSeat, PRESETS, Profile, RuleBot
from .game import SEATS, Referee, faction
from .modes import lineup as strong_lineup, make_bot
from .replay_metrics import summarize

ROLE_TYPES = ("wolf", "villager", "seer", "witch")


def scenarios(seed, count, opponents):
    for root_seed in range(seed, seed + count):
        rng = random.Random(f"{root_seed}:lineup")
        lineup = {seat: rng.choice(opponents) for seat in SEATS}
        for focus in SEATS:
            yield root_seed, focus, lineup


def score(profile, trials, url=None, timeout=60, mode="l1"):
    rows = []
    for seed, focus, lineup in trials:
        players = {seat: RuleBot(profile if seat == focus else lineup[seat], seed, seat) for seat in SEATS}
        if mode != "l1":
            names = strong_lineup(seed,mode)
            for seat in SEATS:
                if seat != focus: players[seat] = make_bot(seed,seat,names[seat])
        if url:
            players[focus] = HttpSeat(url, timeout)
        result = Referee(seed, players, record=True).run()
        role = result["roles"][focus]
        rows.append({
            "seed": seed, "seat": focus, "role": role,
            "won": int(result["winner"] == faction(role)),
            "actions": result["actions"].get(focus, 0),
            "invalid": result["invalid"].get(focus, 0),
            "decision_metrics": summarize(result)[focus],
        })
    return rows


def metrics(rows):
    by_role = {}
    for role in ROLE_TYPES:
        subset = [row for row in rows if row["role"] == role]
        by_role[role] = {"wins": sum(row["won"] for row in subset), "games": len(subset)}
        by_role[role]["rate"] = mean(row["won"] for row in subset)
    return {
        "games": len(rows), "by_role": by_role,
        "macro_win_rate": mean(item["rate"] for item in by_role.values()),
        "actions": sum(row["actions"] for row in rows),
        "invalid_actions": sum(row["invalid"] for row in rows),
        "decision_metrics": {key: sum(row.get("decision_metrics", {}).get(key,0) for row in rows)
                             for key in (rows[0].get("decision_metrics",{}) if rows else {})},
    }


def comparison(candidate_rows, baseline_rows):
    candidate, baseline = metrics(candidate_rows), metrics(baseline_rows)
    by_seed = defaultdict(lambda: defaultdict(list))
    # Seats sharing the same seed and board are kept together in the bootstrap.
    for new, old in zip(candidate_rows, baseline_rows):
        by_seed[new["seed"]][new["role"]].append(new["won"] - old["won"])
    seed_deltas = [mean(mean(values) for values in by_role.values()) for by_role in by_seed.values()]
    rng = random.Random(73013)
    resamples = sorted(
        mean(rng.choices(seed_deltas, k=len(seed_deltas))) for _ in range(1000)
    )
    return {
        "baseline": baseline, "candidate": candidate,
        "macro_delta": candidate["macro_win_rate"] - baseline["macro_win_rate"],
        "paired_seed_bootstrap_95": [resamples[25], resamples[974]],
    }


def train(seed, train_seeds, test_seeds, generations):
    baseline = PRESETS["baseline"]
    champion = baseline
    pool = [PRESETS[name] for name in ("baseline", "aggressive", "skeptical", "bluff")]
    candidates = [Profile(follow=follow, check=check, commitment=commitment, bluff=bluff)
                  for follow, check, commitment, bluff in product((0, 1, 2), (2, 4), (0, 2), (False, True))]
    history = []
    for generation in range(generations):
        trials = list(scenarios(seed + generation * train_seeds, train_seeds, pool))
        best_rate = -1.0
        for profile in [champion, *candidates]:
            rate = metrics(score(profile, trials))["macro_win_rate"]
            if rate > best_rate:
                champion, best_rate = profile, rate
        history.append({
            "generation": generation + 1, "games_per_candidate": len(trials),
            "evaluated_profiles": len(candidates) + 1,
            "profile": asdict(champion), "macro_win_rate": best_rate,
        })
        # Keep a snapshot contender as one of the next generation's opponents.
        pool.append(champion)

    test_start = seed + train_seeds * generations
    test_pool = [PRESETS[name] for name in ("holdout", "aggressive", "skeptical")]
    test_trials = list(scenarios(test_start, test_seeds, test_pool))
    results = comparison(score(champion, test_trials), score(baseline, test_trials))
    promoted = results["paired_seed_bootstrap_95"][0] > 0 and results["candidate"]["invalid_actions"] == 0
    return {
        "train": history, "test_first_seed": test_start, "test_seeds": test_seeds,
        "test_includes_unseen_profile": "holdout", "holdout": results,
        "candidate_profile": asdict(champion),
        "promoted": promoted, "profile": asdict(champion if promoted else baseline),
    }
