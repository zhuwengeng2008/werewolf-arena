"""Stable named opponent lineups. L3 is a proxy, not a validated holdout."""
import random
import hashlib
from pathlib import Path
from .bots import PRESETS, RuleBot
from .game import SEATS
from .strong_bots import StrongBot

VERSION='arena-v2.1'
def source_digest():
    digest=hashlib.sha256()
    for path in sorted(Path(__file__).resolve().parent.glob('*.py')):
        digest.update(path.name.encode()+b'\0'+path.read_bytes().replace(b'\r\n',b'\n')+b'\0')
    return digest.hexdigest()

STYLES=('mixed','reasoner','auditor','deceiver','tactician','skeptic')

def lineup(seed,mode='l1',style='mixed'):
    if mode=='l1': return {s:'baseline' for s in SEATS}
    if style!='mixed': return {s:style for s in SEATS}
    pool=['reasoner','auditor','deceiver','tactician','deceiver','baseline'] if mode=='l2' else ['skeptic','skeptic','tactician','holdout','aggressive','deceiver']
    random.Random(f'{seed}:{mode}:v1:lineup').shuffle(pool)
    return dict(zip(SEATS,pool))

def make_bot(seed,seat,style):
    return RuleBot(PRESETS[style],seed,seat) if style in PRESETS else StrongBot(style,seed,seat)
