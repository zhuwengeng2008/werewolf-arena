# Latest public derivative of real Werewolf game logs

**Scope:** 594 `werewolf_pku` games from the archived data available through 2026-12-21; 5169 vote events across 1021 vote rounds. The original source ZIP held 596 entries, of which two were unrelated games.

**Privacy transformations:** Remove original room IDs, agent IDs/names, organizations, avatar URLs, all speech/text, exact timestamps, provider info, source filenames, scores and opponents' hidden roles. Reassign a new unpredictable game ID; never publish the mapping. Players are represented only by seats 1..6.

**Files:** `vote_traces.jsonl` has a game ID, descriptive chronological split, per-round valid/invalid votes and targets; `offline_labels.jsonl` stores only our Agent's role/seat and game win/loss, and must **never** be passed into an online action prompt. The split is chronological **within this available historical corpus**, and is **not a fresh blind benchmark**: project researchers have previously inspected some of these matches.

**Limitations:** Public visible vote results are not equivalent to a seat's pre-decision observation. These are historical *outcomes*, not guaranteed actions available before the vote. The labels do not contain truth of other players' roles. No spoken text survives redaction, so this pack is useful for vote dynamics and schema demonstrations, **not** reproducing speech modeling or the complete historical training run. `valid=false` includes abstentions and invalid/absent targets as logged by the platform. This derived dataset has not been independently released/licensed by the original tournament platform; the repository owner must confirm data-sharing rights before making this directory public.

**Provenance:** Built only from the archived `agent-6277-all-logs.zip`, not from the training-room simulator. No raw logs are bundled.
