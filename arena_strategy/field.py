"""Public chronology audit. Postgame labels never enter policy views."""
import json, re, hashlib, zipfile
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import datetime, timezone, timedelta
from pathlib import Path
from arena.game import SEATS, plurality
from arena_lab.corpus import normalize, prefixes, fit, opportunities
from arena_lab.signals import parse
from arena_hetero.__main__ import digest

CST=timezone(timedelta(hours=8))
DEFAULT_CUT='2026-12-06T18:00:00+08:00'

def sha(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()

def dump(path,obj):
    with Path(path).open('x',encoding='utf-8') as f:json.dump(obj,f,ensure_ascii=False,indent=2,sort_keys=True)

def split_name(ms,cut):
    return 'recent_observation' if ms>=cut else 'historical'

def signals(text,seat,previous='',day=1):
    # Keep legacy conservative parsing. Independent, anchored compact and
    # explicit ordinary-villager forms are recognition only, not truth.
    sg=parse(text,previous,day,seat,contextual=True)
    role=sg.role;reports=list(sg.reports);retract=sg.retract
    h=re.match(r'^我([1-6]号)[，,]\s*预言家[。.!！]\s*(?:昨晚|首夜|昨夜)?(?:查验|验)([1-6]号)(?:是)?(好人|狼人)[。.!！]',text or '')
    if h and h[1]==seat and h[2]!=seat:
        role='seer';reports.append((h[2],'wolf' if h[3]=='狼人' else 'good'))
    if previous=='seer' and re.match(r'^我(?:现在)?(?:是|为)(?:一个|一名)?(?:普通)?(?:平民|村民)[，,。.!！]',text or ''):
        retract=True;role=''
    return role,tuple(sorted(set(reports))),retract,sg.intent

def ballot_metrics(roles,me,ballots,alive,eliminated,complete,claims,intents):
    c=Counter();t=ballots.get(me);good=roles[me]!='wolf'
    if me not in alive:return c
    c['opportunities']+=1;c['valid_votes']+=int(t in alive and t!=me)
    c['invalid_or_missing']+=int(t not in alive or t==me)
    c['three_alive']+=int(len(alive)==3)
    c['contested_seer']+=int(len([s for s in alive if claims.get(s)=='seer'])>=2)
    c['ties_or_no_elimination']+=int(eliminated is None)
    if good and t in alive and t!=me:
        hit=roles[t]=='wolf'
        c['wolf_hits']+=int(hit);c['wolf_eliminated']+=int(eliminated is not None and roles[eliminated]=='wolf')
        c['target_eliminated']+=int(eliminated==t);c['hit_not_eliminated']+=int(hit and eliminated!=t)
        c['three_alive_hits']+=int(len(alive)==3 and hit)
        c['true_seer_misvotes']+=int(roles[t]=='seer')
        c['teammate_votes_same_target']+=sum(x!=me and roles[x]!='wolf' and y==t for x,y in ballots.items())
        if me in intents:
            c['recognized_own_intents']+=1;c['intent_honored']+=int(intents[me]==t)
        if complete:
            alternatives=[x for x in alive if x!=me and roles[x]=='wolf']
            c['fixed_other_ballot_eligible']+=1
            c['fixed_other_ballot_wolf_possible']+=int(any(plurality([v for x,v in ballots.items() if x!=me]+[alt])==alt for alt in alternatives))
    return c

def run_field(archive,out,cut=DEFAULT_CUT,service_log=None):
    out=Path(out);out.mkdir(parents=True,exist_ok=False)
    dt=datetime.fromisoformat(cut)
    if dt.tzinfo is None:raise ValueError('cutoff must specify timezone')
    cutms=int(dt.timestamp()*1000)
    seen={};reject=[];ignored=0;raw_count=0;records=[]
    with zipfile.ZipFile(archive) as z:
        members=[m for m in z.infolist() if not m.is_dir() and m.filename.endswith('.json')]
        if len(members)>10000 or sum(m.file_size for m in members)>250_000_000:raise ValueError('corpus bounds')
        for m in members:
            raw_count+=1;raw=z.read(m);d=json.loads(raw);r=d['room'];rid=int(r['roomId']);h=hashlib.sha256(raw).hexdigest()
            if rid in seen:
                if seen[rid]!=h:raise ValueError('conflicting room duplicate')
                continue
            seen[rid]=h
            if r['gameType']!='werewolf_pku':ignored+=1;continue
            ms=int(r['startTime'])
            try:n=normalize(d)
            except (ValueError,KeyError,TypeError) as ex:
                reject.append(dict(room=rid,reason=str(ex),start_ms=ms,source_sha256=h));continue
            n['sha256']=h;records.append((ms,rid,h,n,d))
    records.sort(key=lambda x:(x[0],x[1]))
    old=[x for x in records if x[0]<cutms];n=len(old)
    split={rid:('train' if i<n*6//10 else 'validation' if i<n*8//10 else 'historical_holdout') for i,(_,rid,*_) in enumerate(old)}
    recent=[x for x in records if x[0]>=cutms]
    groups=defaultdict(Counter);index=[];samples=Counter();latest=[];votes_detail=[]
    with (out/'observations.jsonl').open('x',encoding='utf-8') as obs,(out/'labels.jsonl').open('x',encoding='utf-8') as labels:
        for ms,rid,h,room,raw in records:
            sp=split.get(rid,'recent_observation');roles=room['labels']['roles'];me=room['labels']['self_seat'];role=roles[me]
            c=groups[sp+':'+role];c['games']+=1;c['wins']+=int(raw['result']['gameResult']=='win')
            ix=dict(room=rid,start=datetime.fromtimestamp(ms/1000,CST).isoformat(),end=datetime.fromtimestamp(raw['room']['endTime']/1000,CST).isoformat(),sha256=h,split=sp,role=role,win=raw['result']['gameResult']=='win',anomalies=room['anomalies'])
            index.append(ix)
            claims={};intents={};own_votes={};active=set(SEATS);features={}
            for e in room['public']:
                day=e['day'];k=e['kind']
                if k=='night_result':active=set(e['alive']);intents={}
                if k=='speech' and e['live'] and e['valid']:
                    seat=e['seat'];ro,reports,retract,intent=signals(e['text'],seat,claims.get(seat,''),day)
                    if retract:claims.pop(seat,None);c['recognized_retractions']+=1
                    elif ro:claims[seat]=ro
                    if intent in active-{seat}:intents[seat]=intent
                if k=='vote_begin':
                    features[day]=dict(claims=dict(claims),intents=dict(intents))
                if k=='ballot':
                    bs=dict(e['ballots']);alive=e['alive_before'];complete=set(bs)==set(alive) and all(v in alive and v!=x for x,v in bs.items()) and plurality(bs.values())==e['eliminated']
                    metrics=ballot_metrics(roles,me,bs,alive,e['eliminated'],complete,claims,intents)
                    c.update(metrics);own_votes[day]=e;active=set(e['alive'])
                    if sp=='recent_observation' and me in alive:
                        votes_detail.append(dict(room=rid,day=day,role=role,alive=len(alive),vote=bs.get(me),target_role=roles.get(bs.get(me)),eliminated=e['eliminated'],eliminated_role=roles.get(e['eliminated']),metrics=dict(metrics)))
            # Only actual villager's public observations; never synthesize seer or witch private receipts.
            if role=='villager':
                for view in prefixes(room):
                    if view.seat!=me or view.round not in own_votes:continue
                    event=own_votes[view.round];vote=dict(event['ballots']).get(me)
                    if vote not in view.choices:continue
                    sid=digest([h,me,view.round]);v=asdict(view)
                    obs.write(json.dumps(dict(sample_id=sid,view=v),ensure_ascii=False)+'\n')
                    labels.write(json.dumps(dict(sample_id=sid,room=rid,split=sp,roles=roles,actual_vote=vote,eliminated=event['eliminated'],winner=room['labels']['winner']),ensure_ascii=False)+'\n')
                    samples[sp]+=1
    logaudit={}
    if service_log:
        raw=Path(service_log).read_text(encoding='utf-8',errors='replace')
        # Logging order can be nonmonotonic. Correlate only unique time/role/seat
        # match in room interval; never assume exact commit or request order.
        pat=re.compile(r"\[(\d{4}-\d{1,2}-\d{1,2} \d{2}:\d{2}:\d{2})\].*?\[req=(\d+)\] \[VOTE-GUARD\] role=(\w+) self='([1-6]号)' final='([1-6]号)' reason=(\S+) sdk_success=(True|False)")
        matched=[];unmatched=0;dedup=set()
        for l in raw.splitlines():
            m=pat.search(l)
            if not m or m.groups() in dedup:continue
            dedup.add(m.groups());stamp=datetime.strptime(m[1],'%Y-%m-%d %H:%M:%S').replace(tzinfo=CST).timestamp()*1000
            hit=[r for ms,rid,h,r,d in recent if ms<=stamp<=d['room']['endTime'] and r['labels']['self_seat']==m[4] and r['labels']['roles'][m[4]]==m[3]]
            if len(hit)==1:matched.append(dict(room=hit[0]['room'],time=m[1],request=m[2],role=m[3],seat=m[4],vote=m[5],reason=m[6],success=m[7]=='True'))
            else:unmatched+=1
        matched.sort(key=lambda x:(x['room'],x['time'],int(x['request'])))
        expected={r['room']:[v['vote'] for v in votes_detail if v['room']==r['room']] for _,_,_,r,_ in recent}
        actual={rid:[v['vote'] for v in matched if v['room']==rid] for rid in expected}
        logaudit=dict(agreement_rooms=sum(actual[rid]==vs for rid,vs in expected.items()),compared_rooms=len(expected),sha256=sha(service_log),vote_guard_matched=matched,unmatched=unmatched,version_confirmed=False)
    # The legacy recognizer is retained for comparable rate estimates. Fit
    # only chronological historical train rooms, never use recent labels.
    calibration=None
    if len(old)>=5:
        model=fit([x[3] for x in old]);calibration=model
        dump(out/'calibration.json',model)
        rates={}
        for group in ('train','validation','historical_holdout','recent_observation'):
            subset=[x[3] for x in records if split.get(x[1],'recent_observation')==group]
            stat=opportunities(subset);weighted=[]
            for k,(hits,total) in stat['counts'].items():
                if k in model['rates'] and total:
                    p=model['rates'][k]['mean'];weighted.append((hits*(1-p)**2+(total-hits)*p*p,total))
            rates[group]=dict(rooms=len(subset),recognized_rates=stat,recognized_behavior_brier=sum(x for x,n in weighted)/sum(n for x,n in weighted) if weighted else None)
        dump(out/'calibration_audit.json',dict(model_sha256=sha(out/'calibration.json'),groups=rates,limits='train-only recognition-rate model; old data previously seen; not human or LLM behavior ground truth'))
    report=dict(kind='field-audit-v33',archive_sha256=sha(archive),cutoff=dt.isoformat(),raw_count=raw_count,non_werewolf=ignored,accepted=len(records),rejected=reject,recent_games=len(recent),groups={k:dict(v) for k,v in groups.items()},rooms=index,recent_votes=votes_detail,public_prefix_counts=dict(samples),service_log=logaudit,limits='chronological split, not unseen historical data; recent deployment attribution unverified; public-only villager prefixes, fixed-other-ballot metric is not causal; rejected rooms not repaired')
    dump(out/'report.json',report)
    return report
