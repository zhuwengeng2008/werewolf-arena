"""Reviewed local decision paths, not original HTTP services or a malware sandbox."""
import ast
import hashlib
import json
import logging
import os
import random
import re
import secrets
import sys
import time
import types
from dataclasses import asdict
from pathlib import Path
from arena.game import Notice, Observation, SEATS
from .external_sources import verify


def load_selected(path,accept,namespace=None):
    """Execute only audited top-level nodes. No third-party app/card startup."""
    mod=types.ModuleType('_lab_selected');mod.__file__=str(path)
    mod.__dict__.update(namespace or {})
    tree=ast.parse(path.read_bytes(),filename=str(path))
    tree.body=[n for n in tree.body if accept(n)]
    exec(compile(tree,str(path),'exec'),mod.__dict__)
    return mod

class Local001:
    def __init__(self,root,profile):
        import llm
        self.llm=llm
        # All calls remain on the original no-model paths, not our Bot.
        llm._cfg=lambda:None
        llm._post=lambda *a,**k: (_ for _ in ()).throw(RuntimeError('network disabled'))
        def allowed(n):
            if isinstance(n,ast.ImportFrom) and n.module=='cards':return False
            if isinstance(n,ast.FunctionDef) and n.name=='create_app':return False
            if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='app' for t in n.targets):return False
            if isinstance(n,ast.If):return False
            return True
        self.app=load_selected(root/'werewolf/app.py',allowed)
    def reset(self,seat,role):
        self.seat=seat;self.role=role;self.games=self.app.Games()
        for k in ('_LAST_SEAT','_DECLARED','_RULE_REC','_NIGHT_INTENT','_WOLF_KILL','_SPOKEN','_DEBUG','_WLOG','_RAW','_CARDS'):
            getattr(self.app,k).clear()
    def notice(self,n):
        if n.status=='start':self.app._LAST_SEAT[self.role]=self.seat
        self.games.perceive(self.app.GameRequest(role=self.role,roomId='local',**asdict(n)))
    def act(self,v):
        message=v.message
        # Source expects separate availability clauses; no added information.
        if v.action=='skill' and v.role=='witch':message=re.sub('[，。]', ';',message or '')
        req=self.app.GameRequest(status=v.action,role=v.role,name=v.seat,round=v.round,message=message,roomId='local')
        resp=self.games.interact(req,self.app.decide)
        return resp.result if resp.success else None

class Local003:
    def __init__(self,root,profile):
        from agent.game import Game, WITCH, WOLF, name, parse_speech, role, round_number, seat, seats, text
        from agent.strategy import Strategy, vote_model
        from agent.tells import tell_model
        from collections import OrderedDict
        from threading import RLock
        ns=locals().copy();ns['LOG']=logging.getLogger('external003')
        self.app=load_selected(root/'main.py',lambda n:isinstance(n,ast.ClassDef) and n.name=='Application',ns)
        self.profile=profile
        self.decision_calls=0
        self.strategy=Strategy(tells=True,decision_layer=True,structured=True,honor_vote_pledge=True,amplify_public_red=True,factual_speech=True,seer_witch_link=False,seer_red_only_d1=False) if profile=='003-v25' else Strategy(seer_witch_link=False,seer_red_only_d1=False)
        if profile=='003-v25' and (vote_model() is None or tell_model() is None):raise RuntimeError('trained numeric model unavailable')
        original=self.strategy._decision_vote
        def counted(*a,**k):
            self.decision_calls+=1;return original(*a,**k)
        self.strategy._decision_vote=counted
    def reset(self,seat,role):
        self.role=role;self.application=self.app.Application(strategy=self.strategy,evidence_tool=None)
    def notice(self,n):
        r=self.application.perceive(dict(role=self.role,deal_id='local',**asdict(n)))
        if not r.get('success'):raise RuntimeError('003 perceive failure')
    def act(self,v):
        r=self.application.interact(dict(role=v.role,deal_id='local',status=v.action,name=v.seat,round=v.round,message=v.message))
        return r.get('result') if r.get('success') else None

class Local004:
    def __init__(self,root,profile):
        from importlib.metadata import version
        if version('werewolf-agent-build-sdk')!='0.0.4':raise RuntimeError('SDK 0.0.4 required')
        from agent_build_sdk.sdk.role_agent import BasicRoleAgent
        from agent_build_sdk.model.werewolf_model import AgentReq
        import llm_client
        self.probes=[]
        def empty(*a,**k):
            self.probes.append(hashlib.sha256(str(a[-1] if a else '').encode()).hexdigest());return ''
        llm_client.ask_llm=empty;llm_client.call_llm=empty
        BasicRoleAgent.llm_caller=empty
        from wolf.wolf_agent import WolfAgent
        from seer.seer_agent import SeerAgent
        from villager.villager_agent import VillagerAgent
        from witch.witch_agent import WitchAgent
        self.classes=dict(wolf=WolfAgent,seer=SeerAgent,villager=VillagerAgent,witch=WitchAgent);self.req=AgentReq
    def reset(self,seat,role):self.role=role;self.agent=self.classes[role](model_name='offline-lab')
    def notice(self,n):
        d=asdict(n)
        if n.status=='start' and self.role=='wolf':d['message']=','.join(re.findall('[1-6]号',n.message or ''))
        self.agent.perceive(self.req(role=self.role,**d))
    def act(self,v):
        resp=self.agent.interact(self.req(role=v.role,status=v.action,name=v.seat,round=v.round,message=v.message))
        return resp.result if resp.success else None


def normalize(raw,role,action):
    # Only unambiguous protocol spelling; never fix illegal/dead targets.
    if isinstance(raw,str) and role=='witch' and action=='skill':
        if raw in ('不用药','不使用药物','不用药物','不使用'):return '不使用'
        m=re.fullmatch(r'([救毒])([1-6])(?:号)?',raw)
        if m:return m[1]+m[2]+'号'
        m=re.fullmatch(r'([救毒])(?:【([1-6]号)】|\[([1-6]号)\])',raw)
        if m:return m[1]+(m[2] or m[3])
    return raw

def main():
    wire=sys.stdout;sys.stdout=sys.stderr
    def send(d):wire.write(json.dumps(d,ensure_ascii=True,separators=(',',':'))+'\n');wire.flush()
    root=Path(os.environ['LAB_EXTERNAL_ROOT']).resolve();profile=os.environ['LAB_EXTERNAL_PROFILE']
    digest=verify(root,profile)
    blocks=[]
    def audit(event,args):
        if event in ('socket.connect','socket.getaddrinfo','socket.gethostbyname','socket.gethostbyname_ex','socket.sendto','subprocess.Popen','os.system','os.exec','os.spawn','os.fork','os.posix_spawn'):
            blocks.append(event);raise RuntimeError('offline external worker blocked '+event)
        if event=='open' and len(args)>2 and isinstance(args[2],int) and args[2] & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND):
            blocks.append(event);raise RuntimeError('offline external worker write denied')
    sys.addaudithook(audit)
    sys.path.insert(0,str(root if profile.startswith('003') else root/'werewolf'))
    # Count source-level exceptions even when the original policy catches them.
    errors=[]
    class Capture(logging.Handler):
        def emit(self,record):
            if record.levelno>=logging.ERROR:errors.append(record.name)
    logging.getLogger().handlers=[Capture()];logging.getLogger().setLevel(logging.ERROR)
    engine={'001':Local001,'003':Local003,'004':Local004}[profile.split('-')[0]](root,profile)
    cursor=();active=None;seed=None
    from importlib.metadata import version
    deps={'001':('pydantic','requests','fastapi','uvicorn'),'003':('numpy',),'004':('werewolf-agent-build-sdk','openai','pydantic')}[profile.split('-')[0]]
    send(dict(ok=True,profile=profile,python=sys.version.split()[0],source_sha256=digest,protocol=1,mode='local-empty',dependencies={k:version(k) for k in deps},blocks=blocks,source_errors=list(errors)))
    for line in sys.stdin:
        try:
            cmd=json.loads(line);op=cmd['op']
            if op=='close':send(dict(ok=True));break
            if op=='init':
                if active is not None:raise RuntimeError('previous game not finished')
                if cmd['mode']!='empty' or cmd['seat'] not in SEATS or cmd['role'] not in ('villager','wolf','seer','witch'):raise ValueError('invalid init')
                seed=int(cmd['seed']);active=(cmd['seat'],cmd['role']);cursor=();engine.reset(*active);send(dict(ok=True));continue
            if active is None or cmd['role']!=active[1]:raise RuntimeError('seat state mismatch')
            notices=tuple(Notice(**n) for n in cmd['notices'])
            if not notices or notices[0].status!='start' or notices[0].name!=active[0] or cursor!=notices[:len(cursor)]:raise RuntimeError('bad inbox prefix')
            if any(n.status=='wolf_speech' for n in notices) and active[1]!='wolf':raise RuntimeError('private wolf notice')
            if any(n.status=='skill_result' for n in notices) and active[1]=='villager':raise RuntimeError('private skill notice')
            for n in notices[len(cursor):]:engine.notice(n)
            cursor=notices
            if op=='finish':
                if notices[-1].status!='result':raise RuntimeError('terminal delivery missing')
                active=None;send(dict(ok=True,delivered=len(cursor),blocks=list(blocks),source_errors=list(errors)));continue
            if op!='act' or cmd['seat']!=active[0]:raise RuntimeError('bad action')
            v=Observation(cmd['seat'],cmd['role'],cmd['action'],cmd['round'],cmd['message'],tuple(cmd['choices']),notices)
            if v.action not in ('vote','discuss','wolf_speech','skill'):raise ValueError('unsupported action')
            random.seed(f'v32:{seed}:{v.seat}:{v.round}:{v.action}:{len(cursor)}');old=secrets.choice;secrets.choice=lambda seq:random.choice(sorted(seq))
            start=time.perf_counter();probes=getattr(engine,'probes',[]);probes.clear();before=getattr(engine,'decision_calls',0)
            try:raw=engine.act(v)
            finally:secrets.choice=old
            result=normalize(raw,v.role,v.action)
            send(dict(ok=True,result=result,raw=raw,probes=probes,timeouts=[],elapsed_ms=round((time.perf_counter()-start)*1000,3),delivered=len(cursor),blocks=list(blocks),source_errors=list(errors),decision_calls=getattr(engine,'decision_calls',0)-before))
        except Exception as e:
            send(dict(ok=False,error=type(e).__name__+': '+str(e)[:200]));break
if __name__=='__main__':main()
