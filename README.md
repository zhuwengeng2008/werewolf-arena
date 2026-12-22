# Arena Lab V3.3 | Six-seat Werewolf Agent Evaluation Lab

> **A research release candidate, not an approved public release.** Historical V3.3 code and curated datasets are included for reproducible local evaluation. Source and data rights must be cleared before publishing on GitHub.

This repository contains the **full V3.2 arena source tree** and V3.3's `Field / Plan / Bench / Replay / Gate` strategy-evaluation modules; it is **not** the previously distributed 21 KB lightweight referee.

## Quick start (no API keys, no model requests)

Python 3.9+ (Python 3.13.5 verified for offline tests) and terminal at repository root:

```bash
python -B VERIFY_PUBLIC.py
```

Generate a fresh 3-game synthetic match replay without any API calls:

```bash
python -B examples/run_local_game.py --games 3 --out output/demo_games.json
```

Or run manually (POSIX/macOS/Linux):

```bash
PYTHONPATH=.:v32 PYTHONHASHSEED=0 PYTHONDONTWRITEBYTECODE=1 python -B -m unittest discover -s tests_v33 -v
PYTHONPATH=.:v32 python -B -m arena_strategy plan --seed 20261222 --count 1 --out /tmp/arena-v33-plan.json
PYTHONPATH=.:v32 python -B -m arena_strategy gate --report-dir evidence/v33/bench --out /tmp/arena-v33-gate.json
```

Windows PowerShell can use `python -B VERIFY_PUBLIC.py` without environment edits. The script creates its demonstration output in a temporary directory and never calls model APIs.

### Layout

- `arena_strategy/`: Field (real-log feature processing), Plan, paired Bench, Replay, Gate.
- `v32/arena/`, `v32/arena_lab/`, `v32/arena_hetero/`: inherited referee, local opponents, replay and arena tools.
- `tests_v33/`: 19 V3.3 strategy tests.
- `evidence/v33/bench/`, `targeted/`: frozen **synthetic/offline** pairing records; no real live win-rate claim.
- `evidence/v33/field/`: **synthetic replacement** for privately held historical real-room observations.
- `data/latest_anonymized/`: **594 real werewolf game results**, represented as anonymized structured vote trajectories plus separate offline labels; data-sharing rights pending.
- `data/historical/`: previous V3.3 and M5 research aggregate results, no raw transcripts.
- `docs/`: source provenance, privacy model, run instructions and limitations.
- `VERIFY_PUBLIC.py` / `PUBLIC_MANIFEST.json`: current public derivative consistency checks.

### Real-text replay and original benchmark certification

Replaying the full original V3.3 experiment requires the original private room data, original external opponent ZIP with the frozen SHA256, a compatible Python 3.9 / SDK environment, and source permission. Those inputs are **not** silently substituted here. Current `VERIFY_PUBLIC.py` does not claim to certify the historical full archive.

**Read:** [Data & privacy](docs/DATA_AND_PRIVACY.md) | [Origin](docs/HISTORICAL_SOURCE.md) | [Limits](docs/LIMITATIONS.md) | [Publishing checklist](docs/GITHUB_RELEASE_CHECKLIST.md)
