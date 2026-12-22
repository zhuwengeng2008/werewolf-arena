"""Play, compare or train six-seat Agents locally."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path
from urllib.parse import urlsplit

from .bots import HttpSeat, PRESETS, Profile, RuleBot
from .experiment import comparison, scenarios, score, train
from .game import NoticeDeliveryError, Referee, SEATS
from .modes import VERSION, STYLES, lineup, make_bot, source_digest
from .replay_metrics import summarize


def load_profile(value):
    if value in PRESETS:
        return PRESETS[value]
    data = json.loads(Path(value).read_text(encoding="utf-8"))
    if "profile" in data:
        data = data["profile"]
    profile = Profile(**data)
    if any(type(weight) is not int or not 0 <= weight <= 20 for weight in
           (profile.follow, profile.check, profile.commitment, profile.audit, profile.poison)):
        raise ValueError("Profile weights must be integers from 0 to 20")
    if type(profile.bluff) is not bool:
        raise ValueError("bluff must be true or false")
    return profile


def positive_int(value):
    count = int(value)
    if count < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return count


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def remote_seats(settings):
    endpoints = {}
    for value in settings:
        seat, equals, url = value.partition("=")
        seat = seat + "号" if seat in tuple(str(i) for i in range(1, 7)) else seat
        endpoint = urlsplit(url)
        if not equals or seat not in SEATS or endpoint.scheme not in {"http", "https"} or not endpoint.netloc:
            raise ValueError("Use --agent 2=http://127.0.0.1:7860")
        url = url.rstrip("/")
        if seat in endpoints or url in endpoints.values():
            raise ValueError("Each configured seat needs a different service instance")
        endpoints[seat] = url
    return endpoints


def agent_url(value):
    return remote_seats(["1=" + value])["1号"] if value else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    play = commands.add_parser("play", help="Run one match")
    play.add_argument("--seed", type=int, default=371090)
    play.add_argument("--profile", default="baseline")
    play.add_argument("--mode", choices=('l1','l2','l3'), default='l1')
    play.add_argument("--style", choices=STYLES, default='mixed')
    play.add_argument("--agent-tag", default=None, help="Caller-supplied Agent version, not independently verified")
    play.add_argument("--model-tag", default=None, help="Non-secret model/config label")
    play.add_argument("--agent", action="append", default=[], metavar="SEAT=URL")
    play.add_argument("--timeout", type=positive_int, default=60)
    play.add_argument("--replay", type=Path)
    compare = commands.add_parser("compare", help="Compare on the same seeds and rotate all seats")
    compare.add_argument("--seed", type=int, default=900000)
    compare.add_argument("--seeds", type=positive_int)
    candidate = compare.add_mutually_exclusive_group(required=True)
    candidate.add_argument("--candidate")
    candidate.add_argument("--candidate-agent", metavar="URL")
    baseline = compare.add_mutually_exclusive_group()
    baseline.add_argument("--baseline")
    baseline.add_argument("--baseline-agent", metavar="URL")
    compare.add_argument("--timeout", type=positive_int, default=60)
    compare.add_argument("--report", type=Path)
    compare.add_argument("--mode", choices=('l1','l2','l3'), default='l1')
    compare.add_argument("--candidate-tag", default=None)
    compare.add_argument("--baseline-tag", default=None)
    compare.add_argument("--model-tag", default=None)
    training = commands.add_parser("train", help="Search rule policy weights in self-play")
    training.add_argument("--seed", type=int, default=170000)
    training.add_argument("--train-seeds", type=positive_int, default=12)
    training.add_argument("--test-seeds", type=positive_int, default=24)
    training.add_argument("--generations", type=positive_int, default=2)
    training.add_argument("--output", type=Path, default=Path("arena_training.json"))
    args = parser.parse_args()
    try:
        if args.command == "play":
            profile = load_profile(args.profile)
            urls = remote_seats(args.agent)
            if args.mode == 'l1' and args.style != 'mixed':
                raise ValueError('Use --mode l2 or l3 for strong styles')
            if args.mode != 'l1' and args.profile != 'baseline':
                raise ValueError('--profile is reserved for L1; use --style for L2/L3')
            names = lineup(args.seed,args.mode,args.style)
            players = {
                seat: HttpSeat(urls[seat], args.timeout) if seat in urls else
                      RuleBot(profile,args.seed,seat) if args.mode == 'l1' else make_bot(args.seed,seat,names[seat])
                for seat in SEATS
            }
            result = Referee(args.seed, players, record=bool(args.replay)).run()
            result['arena'] = {'version':VERSION,'source_sha256':source_digest(),'mode':args.mode,
                               'agent_tag_user_supplied':args.agent_tag,'model_tag_user_supplied':args.model_tag,
                               'rule_profile':asdict(profile) if args.mode=='l1' else None,
                               'lineup':{s:('http' if s in urls else args.profile if args.mode=='l1' else names[s]) for s in SEATS}}
            if args.replay:
                result['decision_metrics'] = summarize(result)
                write_json(args.replay, result)
            output = {key: value for key, value in result.items() if key != "events"}
        elif args.command == "compare":
            candidate_url, baseline_url = agent_url(args.candidate_agent), agent_url(args.baseline_agent)
            count = args.seeds or (1 if candidate_url or baseline_url else 24)
            candidate = load_profile(args.candidate or "baseline")
            baseline = load_profile(args.baseline or "baseline")
            opponents = [PRESETS[name] for name in ("holdout", "aggressive", "skeptical")]
            trials = list(scenarios(args.seed, count, opponents))
            output = comparison(score(candidate, trials, candidate_url, args.timeout, args.mode),
                                score(baseline, trials, baseline_url, args.timeout, args.mode))
            output.update({
                "first_seed": args.seed, "seeds": count,
                "arena_version": VERSION, "arena_source_sha256":source_digest(), "mode": args.mode,
                "candidate_tag_user_supplied":args.candidate_tag,"baseline_tag_user_supplied":args.baseline_tag,
                "model_tag_user_supplied":args.model_tag,
                "candidate_source": "http" if candidate_url else asdict(candidate),
                "baseline_source": "http" if baseline_url else asdict(baseline),
            })
            if args.report:
                write_json(args.report, output)
        else:
            output = train(args.seed, args.train_seeds, args.test_seeds, args.generations)
            write_json(args.output, output)
    except (TypeError, ValueError, OSError, NoticeDeliveryError) as exc:
        parser.error(str(exc))
    print(json.dumps(output, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
