"""Exact prefix replay and new closed-loop branches for local V2.1 games.

Platform exports are NOT accepted: they omit legal private receipts and
request ordering. Forking starts at a real recorded vote action, preserving
all prior actions including already collected (unpublished) votes.
"""
from arena.game import Referee, SEATS, dealt_roles
from .tactical import TacticalBot, lineup


class ReplayError(ValueError): pass


class PrefixReferee(Referee):
    def __init__(self, replay, ordinal, alternate, players):
        super().__init__(replay['seed'],players,record=True)
        if replay['roles']!=self.roles:raise ReplayError('role deck differs from seed')
        self.source=replay['events']; self.ordinal=ordinal;self.alternate=alternate
        self.count=0;self.branched=False;self.fork_view=None;self.original=None
        if not isinstance(self.source,list) or replay.get('invalid'):raise ReplayError('need complete legal local replay')
        if not isinstance(ordinal,int) or ordinal<0:raise ReplayError('invalid action ordinal')
        actions=[e for e in self.source if e.get('event')=='action']
        if ordinal>=len(actions) or actions[ordinal].get('phase')!='vote':raise ReplayError('fork must be at a recorded vote')

    def _ask(self,seat,action,choices=(),message=None,audience=None):
        if not self.branched:
            if self.events!=self.source[:len(self.events)]:raise ReplayError('prefix notices diverged')
            if len(self.events)>=len(self.source):raise ReplayError('prefix exhausted')
            original=self.source[len(self.events)]
            expected={'event':'action','round':self.round,'seat':seat,'phase':action,'choices':list(choices),'audience':audience or [seat]}
            if any(original.get(k)!=v for k,v in expected.items()) or not original.get('valid') or original.get('error'):
                raise ReplayError('prefix action mismatch')
            if self.count==self.ordinal:
                if self.alternate not in tuple(choices):raise ReplayError('illegal fork action')
                self.branched=True;self.original=original['result']
                from arena.game import Observation
                self.fork_view=Observation(seat,self.roles[seat],action,self.round,message,tuple(choices),tuple(self.inboxes[seat]))
                submitted=self.alternate
            else:submitted=original.get('submitted')
            player=self.players[seat]
            class Fixed:
                def act(self,view):return submitted
            self.players[seat]=Fixed()
            try:result=super()._ask(seat,action,choices,message,audience)
            finally:self.players[seat]=player
            if not self.branched and self.events[-1]!=original:raise ReplayError('prefix action output mismatch')
            self.count+=1;return result
        self.count+=1
        return super()._ask(seat,action,choices,message,audience)


def fork(replay,ordinal,alternate,model=None,mode='l4'):
    if mode not in ('l4','stress','l4-v31','stress-v31'):raise ValueError('unknown continuation mode')
    seed=replay['seed'];actions=[e for e in replay['events'] if e['event']=='action']
    if type(ordinal)!=int or ordinal<0 or ordinal>=len(actions):raise ReplayError('bad ordinal')
    original=actions[ordinal]['result'];seat=actions[ordinal]['seat'];results=[];views=[]
    for target in (original,alternate):
        bots={s:TacticalBot(style,seed,s,model,contextual=mode.endswith('-v31')) for s,style in lineup(seed,mode).items()}
        game=PrefixReferee(replay,ordinal,target,bots);result=game.run()
        if not game.branched or result['invalid']:raise ReplayError('invalid continuation')
        results.append(result);views.append(game.fork_view)
    if views[0]!=views[1]:raise ReplayError('counterfactual prefixes differ')
    return dict(seed=seed,action_ordinal=ordinal,seat=seat,original=original,alternate=alternate,mode=mode,
                note='simulated branches, prior unpublished votes fixed, later actions regenerated; not a replay of real human/LLM responses',
                baseline=results[0],candidate=results[1])
