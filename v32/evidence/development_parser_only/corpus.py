"""Offline public corpus importer. Never pass room/player labels to a policy."""
import hashlib
import json
import re
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from arena.game import SEATS, ROLES, Notice, Observation, plurality, terminal, faction
from .signals import parse


def digest(data): return hashlib.sha256(data).hexdigest()

def load_rooms(path):
    path = Path(path)
    if path.is_dir(): blobs = [p.read_bytes() for p in sorted(path.rglob('*.json'))]
    else:
        with zipfile.ZipFile(path) as z:
            members = [m for m in z.infolist() if not m.is_dir() and m.filename.endswith('.json')]
            if len(members)>10000 or sum(m.file_size for m in members)>250_000_000: raise ValueError('corpus too large')
            blobs = [z.read(m) for m in members]
    rooms = {}
    for raw in blobs:
        d = json.loads(raw)
        room = int(d['room']['roomId'])
        record = normalize(d)
        record['sha256'] = digest(raw)
        if room in rooms:
            prev = rooms[room]
            if {k:v for k,v in prev.items() if k!='sha256'} != {k:v for k,v in record.items() if k!='sha256'}:
                raise ValueError('conflicting room duplicate: '+str(room))
            continue
        rooms[room] = record
    if not rooms: raise ValueError('empty corpus')
    return [rooms[k] for k in sorted(rooms)]


def normalize(d):
    """All playerList roles ignored until offline label construction.

    Public votes are sealed until settlement. Invalid/missing votes are not
    synthesized. No private phase, audio URL, agent name or ID in public data.
    """
    agents = [d['myAgent']] + d['otherAgents']
    roles = {a['mockName']:a['role'] for a in agents}
    if set(roles)!=set(SEATS) or sorted(roles.values())!=sorted(ROLES): raise ValueError('invalid roles')
    events = d['publicEvents']; idx = [e['index'] for e in events]
    if idx!=sorted(set(idx)): raise ValueError('event ordering')
    out=[]; alive=set(SEATS); ballot=None; phase=''; day=0; anomalies=[]; speech_seen=set(); winner=None
    def append(kind,e,**fields): out.append(dict(kind=kind,index=e['index'],day=e['round'],**fields))
    def census(e):
        p=e['playerList']; s={a['mockName'] for a in p if a['playerStatus']=='alive'}
        if {a['mockName'] for a in p}!=set(SEATS) or not s<=alive: raise ValueError('invalid public census')
        return s
    for e in events:
        typ=e['eventType']; rd=e['round']
        if typ=='nightBegin':
            if ballot is not None or rd!=day+1: raise ValueError('unfinished round')
            day=rd;phase='night';append('night',e)
        elif typ=='nightResult':
            if rd!=day or phase!='night': raise ValueError('unexpected night result')
            remaining=census(e);append('night_result',e,dead=sorted(alive-remaining),alive=sorted(remaining));alive=remaining;phase='dawn'
        elif typ=='discussBegin':
            if rd!=day or phase!='dawn': raise ValueError('unexpected discuss')
            phase='discuss';speech_seen=set();append('discuss_begin',e,alive=sorted(alive))
        elif typ in ('agentSpeech','speechViolation'):
            seat=e.get('mockName'); text=e.get('text')
            if typ=='speechViolation':
                m=re.match(r'^([1-6]号)',text or '');seat=m[1] if m else None
            if seat not in SEATS: continue # loading placeholder
            if rd!=day or phase not in ('dawn','discuss','settled'): raise ValueError('unexpected speech')
            live=phase=='discuss' and seat in alive
            if live and seat in speech_seen: raise ValueError('duplicate live speech')
            if live:speech_seen.add(seat)
            append('speech',e,seat=seat,text=text if typ=='agentSpeech' and isinstance(text,str) else '',valid=typ=='agentSpeech' and bool(text),live=live)
        elif typ=='voteBegin':
            if rd!=day or phase!='discuss' or ballot is not None: raise ValueError('unexpected vote')
            ballot={};phase='vote';append('vote_begin',e,alive=sorted(alive))
            if speech_seen!=alive: anomalies.append('incomplete_speech_opportunities:'+str(day))
        elif typ=='vote':
            s=e.get('mockName');t=e.get('voteToMockName');valid=e.get('voteIsValid') is True
            if rd!=day or phase!='vote' or s not in alive or s in ballot: raise ValueError('invalid vote census')
            if valid and (t not in alive or t==s): raise ValueError('invalid legal vote')
            ballot[s]=t if valid else None
        elif typ=='voteResult':
            if rd!=day or phase!='vote' or ballot is None: raise ValueError('unexpected ballot closure')
            remaining=census(e);dead=alive-remaining
            if len(dead)>1: raise ValueError('invalid vote settlement')
            eliminated=next(iter(dead),None)
            if set(ballot)!=alive: anomalies.append('missing_vote:'+str(day))
            if plurality(ballot.values())!=eliminated: anomalies.append('plurality_disagreement:'+str(day))
            append('ballot',e,ballots=sorted(ballot.items()),alive_before=sorted(alive),eliminated=eliminated,alive=sorted(remaining))
            ballot=None;alive=remaining;phase='settled'
        elif typ=='gameResult':
            if ballot is not None or winner: raise ValueError('invalid game result')
            text=e.get('text') or ''
            winner='good' if '好人阵营获胜' in text else 'wolf' if '狼人阵营获胜' in text else None
            if not winner:raise ValueError('unknown winner')
            expected=terminal(roles,alive) or ('wolf' if day>=4 else None)
            if expected!=winner: anomalies.append('terminal_disagreement')
            append('end',e,winner=winner)
    if not winner:raise ValueError('unfinished game')
    me=d['myAgent']; win=d['result']['gameResult']=='win'
    if win!=(winner==faction(me['role'])):raise ValueError('winner mismatch')
    return dict(room=int(d['room']['roomId']),public=out,labels=dict(roles=roles,self_seat=me['mockName'],score=d['result']['score'],winner=winner),anomalies=anomalies)


def splits(rooms):
    n=len(rooms); a=n*6//10;b=n*8//10
    if a==0 or b==a or n==b: raise ValueError('need at least five rooms')
    return {'train':rooms[:a],'validation':rooms[a:b],'holdout':rooms[b:]}


def opportunities(rooms):
    """Counts conditional on actual live speaking opportunities; parse failures
    are recorded separately, not classified as intentional hiding or abstention.
    Labels are used only inside this offline function.
    """
    counts=defaultdict(lambda:[0,0]);coverage=Counter(); labels=Counter()
    def add(key,yes): counts[key][0]+=int(yes);counts[key][1]+=1
    for room in rooms:
        roles=room['labels']['roles'];claims={};reports={};intents={};seen=set();alive=set(SEATS)
        for e in room['public']:
            day=e['day'];kind=e['kind']
            if kind=='night_result':alive=set(e['alive'])
            if kind=='speech' and e['live']:
                s=e['seat'];role=roles[s];coverage['live_speech_opportunities']+=1
                if not e['valid']:coverage['invalid_speech']+=1;continue
                coverage['valid_speech']+=1
                old=claims.get(s,'');sig=parse(e['text'],old,day,s)
                if day==1 and s!=room['labels']['self_seat']:
                    pressure=any(t==s and side=='wolf' for sp,reps in reports.items() if sp in alive and sp!=s for t,side in reps)
                    add('seer_claim:'+role, sig.role=='seer')
                    add('seer_claim:'+role+':'+('pressured' if pressure else 'unpressured'), sig.role=='seer')
                    add('witch_claim:'+role,sig.role=='witch')
                if sig.role:claims[s]=sig.role;coverage['recognized_'+sig.role]+=1
                if sig.retract:claims.pop(s,None);reports.pop(s,None)
                elif sig.reports:reports.setdefault(s,set()).update(sig.reports);coverage['recognized_report']+=len(sig.reports)
                if sig.intent in alive-{s}:intents[day,s]=sig.intent;coverage['recognized_vote_intent']+=1
                if s in claims and claims[s]=='seer' and roles[s]!='seer':labels['recognized_false_seer_speeches:'+roles[s]]+=1
            if kind=='ballot':
                votes=dict(e['ballots']);coverage['ballots']+=len(votes);coverage['invalid_ballots']+=sum(v is None for v in votes.values())
                for s,t in votes.items():
                    if s!=room['labels']['self_seat'] and t is not None and (day,s) in intents:
                        add('intent_honor:'+('wolf' if roles[s]=='wolf' else 'good'),intents[day,s]==t)
                    if t and roles[s]!='wolf':coverage['good_votes']+=1;coverage['good_wolf_hits']+=int(roles[t]=='wolf')
                ws=[s for s in votes if roles[s]=='wolf']
                if len(ws)==2 and all(votes[s] is not None for s in ws) and room['labels']['self_seat'] not in ws:add('wolf_same_vote',votes[ws[0]]==votes[ws[1]])
                alive=set(e['alive'])
    return dict(counts=dict(sorted(counts.items())),coverage=dict(coverage),offline_labels=dict(labels))


def fit(rooms):
    groups=splits(rooms); data=opportunities(groups['train']);
    # Uniform Beta(1,1) smoothing; recognition probabilities, not semantic ground truth.
    rates={k:{'k':v[0],'n':v[1],'mean':(v[0]+1)/(v[1]+2)} for k,v in data['counts'].items()}
    return dict(schema=1,method='recognized_behavior_beta_1_1_train_only',train_rooms=[r['room'] for r in groups['train']],train_hashes=[r['sha256'] for r in groups['train']],rates=rates)


def report(rooms,model):
    groups=splits(rooms);out={}
    for name,rs in groups.items():
        stats=opportunities(rs);errors=[]
        for key,(k,n) in stats['counts'].items():
            if key in model['rates']:
                p=model['rates'][key]['mean'];errors.append((k*(1-p)**2+(n-k)*p*p,n))
        out[name]=dict(rooms=[r['room'] for r in rs],stats=stats,recognized_behavior_brier=sum(x for x,n in errors)/sum(n for x,n in errors) if errors else None)
    return dict(splits=out,anomalies={str(r['room']):r['anomalies'] for r in rooms if r['anomalies']},games=len(rooms),source_note='public chronology reconstructed; private receipts and actual service delivery unavailable; earlier games may have been seen in prior research')


def prefixes(room):
    """Pure public-prefix records: no label dictionary, future votes, room result,
    or private receipt. Hypothetical villager seat, not claimed actual role.
    """
    notices=[]
    for e in room['public']:
        day=e['day'];k=e['kind']
        if k=='night': notices.append(Notice('night',day))
        elif k=='night_result':notices.append(Notice('night_info',day,message=('昨晚'+'、'.join(e['dead'])+'出局') if e['dead'] else '平安夜'))
        elif k=='discuss_begin':notices.append(Notice('discuss',day))
        elif k=='speech' and e['valid']:notices.append(Notice('discuss',day,e['seat'],e['text']))
        elif k=='vote_begin':
            for seat in e['alive']:
                choices=tuple(s for s in e['alive'] if s!=seat)
                yield Observation(seat,'villager','vote',day,','.join(choices),choices,(Notice('start',1,seat),*notices))
        elif k=='ballot':
            for s,t in e['ballots']:
                if t:notices.append(Notice('vote',day,s,t))
            notices.append(Notice('vote_result',day,e['eliminated'],(e['eliminated']+'被投票出局') if e['eliminated'] else '平票，无人出局'))
