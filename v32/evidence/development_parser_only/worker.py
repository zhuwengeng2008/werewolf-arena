"""Child process running a real, trusted local Agent source via ASGI/SDK.

JSON-lines stdin/stdout is the only parent IPC. Full prompt text is not
returned. Actual SDK model calls are replaced BEFORE app import; no vendor
network calls. This is not an OS sandbox for untrusted Python repositories.
"""
import contextvars
import hashlib
import json
import logging
import os
import random
import secrets
import sys
import time
from dataclasses import asdict
from pathlib import Path
from arena.game import Notice, Observation
from .tactical import TacticalBot


def main():
    wire=sys.stdout;sys.stdout=sys.stderr
    def send(d):
        wire.write(json.dumps(d,ensure_ascii=True,separators=(',',':'))+'\n');wire.flush()
    # Defense against accidental network use. TestClient uses an in-process
    # ASGI transport; trusted source only, not a security boundary for malware.
    def audit(event,args):
        if event in ('socket.connect','socket.getaddrinfo','socket.gethostbyname','socket.gethostbyname_ex','socket.sendto'):
            raise RuntimeError('offline worker network disabled')
    sys.addaudithook(audit)
    from importlib.metadata import version
    if version('werewolf-agent-build-sdk')!='0.0.4':raise RuntimeError('SDK 0.0.4 required')
    from agent_build_sdk.sdk.role_agent import BasicRoleAgent
    from fastapi.testclient import TestClient
    ctx=contextvars.ContextVar('lab_model_view',default=None)
    def replacement(self,prompt,*args,**kwargs):
        data=ctx.get()
        if data is None:raise RuntimeError('unexpected model invocation outside action')
        v,seed,mode,probes,config,timeouts=data
        probes.append(hashlib.sha256(str(prompt).encode()).hexdigest())
        if mode=='empty':return None
        if mode=='timeout':time.sleep(.065);return 'late answer must be discarded'
        return TacticalBot('adaptive',seed,v.seat,config).act(v)
    BasicRoleAgent.llm_caller=replacement
    import app as application
    expected=Path(os.environ['LAB_AGENT_ROOT'])/'werewolf'/'app.py'
    if Path(application.__file__).resolve()!=expected.resolve():raise RuntimeError('wrong Agent module imported')
    logging.disable(logging.CRITICAL)
    # Simulated deadline: real bounded wrapper, shorter research-only wait.
    bounded=application._bounded_llm
    def with_timeout(call,prompt,args,kwargs,*,slots,seconds,label):
        data=ctx.get()
        if data and data[2]=='timeout':seconds=min(seconds,.020)
        result=bounded(call,prompt,args,kwargs,slots=slots,seconds=seconds,label=label)
        meta=application._CURRENT_INTERACTION.get()
        if data and meta and meta.get("model")=="timeout":data[5].append(label)
        return result
    application._bounded_llm=with_timeout
    cursor=();active=None; seed=None;mode=None;config={}
    def post(client,kind,payload):
        r=client.post('/agent/'+kind,json=payload)
        if r.status_code!=200:raise RuntimeError('ASGI status '+str(r.status_code))
        d=r.json()
        if not isinstance(d,dict) or d.get('success') is not True:raise RuntimeError('ASGI '+kind+' failed')
        if kind=='interact' and set(d)!= {'success','result'}:raise RuntimeError('unexpected action wire keys')
        return d
    def flush(client,role,notices):
        nonlocal cursor
        if tuple(notices[:len(cursor)])!=cursor:raise RuntimeError('inbox prefix changed')
        for n in notices[len(cursor):]:
            post(client,'perceive',{'role':role,**asdict(n)})
        cursor=tuple(notices)
    with TestClient(application.app) as client:
        send({'ok':True,'python':sys.version.split()[0],'sdk':version('werewolf-agent-build-sdk'),'protocol':1})
        for line in sys.stdin:
            try:
                cmd=json.loads(line);op=cmd['op']
                if op=='close':send({'ok':True});break
                if op=='init':
                    post(client,'init',{});cursor=();active=(cmd['seat'],cmd['role']);seed=int(cmd['seed']);mode=cmd['mode'];config=cmd.get('model',{})
                    if mode not in ('timely','empty','timeout'):raise ValueError('bad model mode')
                    send({'ok':True});continue
                if not active:raise RuntimeError('worker not initialized')
                notices=tuple(Notice(**n) for n in cmd['notices'])
                if cmd['role']!=active[1]:raise RuntimeError('role changed')
                if not notices or notices[0].status!='start' or notices[0].name!=active[0]:raise RuntimeError('wrong seat inbox')
                flush(client,cmd['role'],notices)
                if op=='finish':
                    if notices[-1].status!='result':raise RuntimeError('missing terminal notice')
                    active=None;send({'ok':True,'delivered':len(cursor)});continue
                if op!='act' or cmd['seat']!=active[0]:raise RuntimeError('bad action command')
                v=Observation(cmd['seat'],cmd['role'],cmd['action'],cmd['round'],cmd['message'],tuple(cmd['choices']),notices)
                probes=[];timeouts=[];token=ctx.set((v,seed,mode,probes,config,timeouts));old_choice=secrets.choice
                rng=random.Random(f'lab3:{seed}:{v.seat}:{v.round}:{v.action}:agent-choice')
                secrets.choice=lambda seq:rng.choice(sorted(seq))
                started=time.perf_counter()
                try:
                    result=post(client,'interact',{'role':v.role,'status':v.action,'round':v.round,'name':v.seat,'message':v.message})['result']
                finally:
                    if mode=='timeout':time.sleep(.075) # drain late substitute, not next game's context
                    secrets.choice=old_choice;ctx.reset(token)
                send({'ok':True,'result':result,'probes':probes,'timeouts':timeouts,'elapsed_ms':round((time.perf_counter()-started)*1000,3),'delivered':len(cursor)})
            except Exception as exc:
                send({'ok':False,'error':type(exc).__name__+': '+str(exc)[:240]});break

if __name__=='__main__':main()
