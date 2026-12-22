"""Simulate independent six-seat play using built-in frozen tactical bots. No API."""
from pathlib import Path
import argparse, json, sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'v32'))
from arena.game import SEATS, Referee
from arena_lab.tactical import TacticalBot
from arena_hetero.__main__ import LocalBot, audit_game

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--seed',type=int,default=20261222)
    ap.add_argument('--games',type=int,default=3)
    ap.add_argument('--out',type=Path,default=ROOT/'output'/'demo_games.json')
    args=ap.parse_args()
    if not 1<=args.games<=1000:ap.error('games must be in 1..1000')
    results=[]
    for seed in range(args.seed,args.seed+args.games):
        players={seat:LocalBot(TacticalBot('adaptive',seed,seat,{},contextual=True)) for seat in SEATS}
        game=Referee(seed,players,True).run()
        game['assignment']={seat:'local-synthetic' for seat in SEATS}
        game['traces']={seat:bot.trace for seat,bot in players.items()}
        game['finish']={seat:bot.finish for seat,bot in players.items()}
        action_count=sum(game['actions'].values())
        assert audit_game(game)==action_count
        results.append({'seed':seed,'game':game,'validated_actions':action_count})
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps({'type':'synthetic_simulation','games':results},ensure_ascii=False,indent=2),encoding='utf8')
    print('OFFLINE GAMES:',len(results),'INVALID ACTIONS:',sum(len(r['game'].get('invalid',{})) for r in results),'MODEL CALLS: 0')
    print('Replay:',args.out.resolve())

if __name__=='__main__':main()
