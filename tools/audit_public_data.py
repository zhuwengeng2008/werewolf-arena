"""Validate the public derivative of historical game logs (not a consent checker)."""
from pathlib import Path
import json,sys
ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'data'/'latest_anonymized'

def load_jsonl(p):
    return [json.loads(line) for line in p.read_text(encoding='utf8').splitlines() if line.strip()]

def run():
    games=load_jsonl(DATA/'vote_traces.jsonl')
    labels=load_jsonl(DATA/'offline_labels.jsonl')
    assert len(games)==len(labels)==594
    ga={g['game_id']:g for g in games}
    la={l['game_id']:l for l in labels}
    assert len(ga)==594 and len(la)==594 and ga.keys()==la.keys()
    allowed_splits={'fit','validation','chronological_holdout_descriptive'}
    n=0;valid=0
    for ident,g in ga.items():
        assert set(g)=={'game_id','split','ballot_rounds'}
        assert g['split'] in allowed_splits and la[ident]['split']==g['split']
        assert set(la[ident])=={'game_id','split','subject_role','subject_seat','subject_game_result'}
        assert la[ident]['subject_role'] in ('wolf','villager','seer','witch')
        assert la[ident]['subject_seat'] in range(1,7)
        assert la[ident]['subject_game_result'] in ('win','lost')
        for r in g['ballot_rounds']:
            assert set(r)=={'round','votes'} and isinstance(r['round'],int)
            for e in r['votes']:
                assert set(e)=={'round','voter_seat','target_seat','valid'}
                assert isinstance(e['round'],int) and e['round']==r['round']
                assert e['voter_seat'] in range(1,7)
                assert e['target_seat'] is None or e['target_seat'] in range(1,7)
                assert type(e['valid']) is bool
                n+=1;valid+=int(e['valid'])
    assert n==5169 and valid==4938
    print(f'PUBLIC DATA SCHEMA PASS: {len(games)} games, {n} votes, {valid} valid votes')

if __name__=='__main__':run()
