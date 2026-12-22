"""V3.1.1 conservative clause recognizer for the contextual opponent family.

Recognizes explicit current speaker assertions only. This is not a general
Chinese semantic parser. Ambiguous scope, quotations, alternative targets and
hypotheticals intentionally abstain. Public claims remain unverified speech.
The old V3.0 parser is retained by signals.parse(contextual=False).
"""
import re
import unicodedata
from .signals import Signals, QUOTE, ATTRIBUTED

SEAT = r'([1-6]号)'
SIDE = r'(不是狼人|非狼人|狼人|好人|金水|查杀)'
UNCERTAIN = re.compile(r'如果|假如|假设|倘若|若|要是|一旦|除非|否则|可能|据说|不确定|也许|或许|假定|举例|例如|比如|假装|假冒|试探性|[?？]')
FOREIGN = re.compile(r'(?:[1-6]号|他|她|对方|别人|有人)\s*(?:认为|觉得|建议|要求|希望|让|叫|主张|倾向|支持|相信|怀疑|不信|站边|归票|投)|转述|引用|听说|听到|(?:说|称|表示|报验|发言)[:：]')
CLAIM = re.compile(r'(?:我(?:本人)?(?:是|才是|就是真|是真|认|跳)|本人(?:是)?)(?:[1-6]号)?(?:真)?(预言家|女巫)(?:身份|牌)?')
OWN_LABEL = re.compile(r'([1-6]号)\s*[,，:]?\s*(?:真)?(预言家|女巫)(?:身份|牌)?')
RETRACT = re.compile(r'我(?:现在)?(?:退水|(?:撤回|取消|放弃|不再声称|不再是|不是)(?:我的)?(?:预言家|女巫)(?:身份|牌)?)')
TIME = r'(?:昨晚|昨夜|首夜|第一晚|第一夜|第[1-4一二三四][夜晚天])'
# Explicit check plus result, or a tightly linked comma continuation. The
# repeated target must be identical to the actual reported check target.
CHECK_PREFIX = r'(?:我)?'+TIME+r'?(?:我)?(?:已经|已|再次|继续|先)?(?:查验过|查验了|查验|查了|验了|验过|验的(?:是)?|首验|验)\s*'
REPORT_HEAD = re.compile(CHECK_PREFIX+SEAT+r'\s*(?:(?:结果|身份)(?:是|为|显示)?\s*[:：]?\s*|是|为)?\s*'+SIDE)
CHECK_ONLY = re.compile(CHECK_PREFIX+SEAT)
RESULT = re.compile(r'(?:(?:结果|身份|确认)(?:仍然|仍)?\s*)?(?:(?:([1-6]号)|他|她)\s*)?(?:是|为|显示|[:：])?\s*'+SIDE)
MULTI = re.compile(CHECK_PREFIX+r'([1-6]号(?:、[1-6]号)+)\s*(?:均|都)(?:是|为)'+SIDE)
LIST_ITEM = re.compile(SEAT+r'\s*(?:是|为|[:：])\s*'+SIDE)
OWN_GOLD = re.compile(SEAT+r'\s*(?:是|为)?\s*我的?(金水|查杀|银水)')
GOLD_FIRST = re.compile(r'我的?(金水|查杀|银水)(?:是|为|[:：])\s*'+SEAT)
SHORT_REPORT = re.compile(SEAT+r'\s*(?:是|为|[:：])?\s*(金水|查杀)')
SAVE = re.compile(r'(?:我(?:昨晚|首夜|昨夜)?|(?:昨晚|首夜|昨夜)我)(?:用了解药救了?|用解药救了?|救了|救下)\s*'+SEAT)
SAVED_PRONOUN = re.compile(r'我(?:昨晚|首夜|昨夜)?(?:用了解药|用解药)救了?(?:他|她)')
SUPPORT = re.compile(r'(?:我(?:本人)?|本人)?(?:现在|目前|本轮|今天)?(?:暂时|暂且|仍然|依然|更)?(?:站边|支持|信任|相信|认可|认同|跟随|跟票|听从|同意(?:其)?归票)\s*'+SEAT+r'(?:的(?:预言家身份|归票建议|归票))?')
# A bare "倾向3号" is ambiguous. "倾向站边3号" is explicit.
LEAN_SUPPORT = re.compile(r'(?:我|本人)?(?:现在|目前|暂时)?(?:更)?倾向(?:于)?(?:站边|支持|相信|认可)\s*'+SEAT)
CHALLENGE = re.compile(r'(?:我(?:本人)?|本人)?(?:现在|目前|本轮|今天)?(?:暂时|暂且|仍然|依然|更)?(?:不(?:太|再)?信任|不(?:太|再)?相信|不(?:太)?信|不(?:太|再)?认可|不站边|质疑|怀疑|反对|否定|踩|点踩)\s*'+SEAT+r'(?:的(?:预言家身份|归票建议|归票|发言|报验(?:依据)?|判断)|对我的查杀)?')
WITHDRAW = re.compile(r'(?:我|本人)(?:现在|目前)?(?:不再(?:站边|支持|怀疑|质疑|反对)|不(?:怀疑|质疑|反对)|撤回对)\s*'+SEAT+r'(?:的(?:支持|质疑|怀疑|站边))?')
SUSPECT = re.compile(r'(?:我|本人)(?:现在|目前|暂时)?(?:更)?(?:倾向(?:于)?|认为|觉得|判断)\s*'+SEAT+r'(?:是|为|像)(?:一只|一张)?(?:狼人|狼牌|狼)')
VOTE = re.compile(r'(?:我(?:本人)?(?:今天|本轮|这轮|现在)?(?:更|暂时|暂定)?(?:倾向|建议|决定|会|要|准备)?(?:今天|本轮|这轮)?(?:集中|统一|优先|先|主)?(?:投票给|投给|投|出|票给|归票|归)|(?:今天|本轮|这轮)(?:我|必须|请(?:大家|好人|村民|全员)?|建议(?:大家|好人)?|优先)?(?:集中|统一|优先|先|全票)*(?:投票给|投给|投|出|归票|归)|(?:暂定|当前|本轮|今天)?主票(?:给|投给|投)?|(?:请(?:大家|好人|村民|全员)|建议(?:大家|好人)?(?:本轮|今天)?)(?:集中|统一|优先|先|全票)*(?:投|出|归票)|全票出)\s*[:：]?\s*([1-6])号?')
APPEAL = re.compile(r'(?:我)?(?:今天|本轮|这轮)?(?:请|建议)(?:大家|好人|村民|全员)?(?:今天|本轮)?(?:把票(?:统一)?集中(?:到|给)|(?:集中|统一|优先|先|全票)*(?:投|出|归票))\s*([1-6])号?')
CHANGE = re.compile(r'(?:我|本人)?(?:现在|今天|本轮)?(?:改投|转投|改票(?:给|投)?)\s*[:：]?\s*([1-6])号?')
CANCEL_VOTE = re.compile(r'(?:(?:我|本人)?(?:撤回|取消|收回)(?:之前的|原来的|我的)?(?:主票|归票|票向)|(?:我|本人)(?:今天|本轮|现在)?(?:不再投|不投)\s*[1-6]号(?:了)?)')
ALTERNATIVE = re.compile(r'^(?:或(?:者)?|还是|与|和|、|/|以及|前提是|条件是|除非|要么)')


def parse_contextual(text, previous='', day=None, seat=None):
    text = unicodedata.normalize('NFKC', text or '')
    text = QUOTE.sub('〔引语〕', text)
    # Reject unmatched quotes (including apostrophe-like Chinese quotation marks).
    if any(x in text for x in ('“','”','「','」','『','』','‘','’','"')):
        return Signals()
    prefix = re.match(r'^\s*([1-6]号)(?:发言)?\s*[:：]\s*', text)
    if prefix:
        if seat and prefix[1] != seat: return Signals()
        text=text[prefix.end():]
    role=''; active=previous; reports=[]; saved=''; retract=False
    intents=set(); supports={}; anchors=[]; suspects=[]; changed=False
    def record(t,side):
        if t==seat:return
        pair=(t,'wolf' if side in ('狼人','查杀') else 'good')
        if pair not in reports:reports.append(pair)
    def declare(r):
        nonlocal role,active,retract,saved
        if retract:return
        if active and active!=r: reports.clear();saved=''
        role=active=r;retract=False
    for sentence in re.split(r'[。！!；;\n]',text):
        if not sentence.strip() or '?' in sentence or '？' in sentence or '〔引语〕' in sentence:continue
        clauses=[s.strip() for s in re.split(r'[,，]',sentence) if s.strip()]
        foreign=False; previous_save=False; i=0
        while i<len(clauses):
            clause=clauses[i]; i+=1
            if i<len(clauses) and re.match(r'^(?:如果|假如|若|要是|除非|条件是|前提是)',clauses[i]) and not re.match(r'^(?:若|如果)(?:平票|[1-6]号?(?:不是狼|出局|死后))',clauses[i]):
                continue
            # Attribution persists to the end of the sentence, even across a
            # comma followed by "我". A fresh sentence is required to reset.
            if UNCERTAIN.search(clause) or ATTRIBUTED.search(clause) or FOREIGN.search(clause) or re.match(r'^大家(?:认为|觉得|建议|希望|支持|投|归票)',clause):
                foreign=True
            if foreign:continue
            m=RETRACT.fullmatch(clause)
            if m:
                retract=True;role=active='';reports.clear();saved='';continue
            # Real openings frequently separate the self seat and role by a
            # comma. Require the authoritative seat to match and an exact
            # adjacent role clause; do not consume a third person's identity.
            own=re.fullmatch(r'(?:我是|本人是)?([1-6]号)',clause)
            if own and seat and own[1]!=seat and clause.startswith(('我是','本人是')):return Signals()
            if own and own[1]==seat and i<len(clauses):
                m=re.fullmatch(r'(?:(?:也|才|就)是)?(?:真)?(预言家|女巫)(?:身份|牌)?',clauses[i])
                if m:declare('seer' if m[1]=='预言家' else 'witch');i+=1;continue
            m=re.fullmatch(r'我(?:选择)?(?:公开|亮明|亮出)(预言家|女巫)身份',clause)
            if m:declare('seer' if m[1]=='预言家' else 'witch');continue
            m=CLAIM.fullmatch(clause)
            if m:
                claimed_seat=re.search(r'[1-6]号',clause)
                if claimed_seat and seat and claimed_seat[0]!=seat:return Signals()
                if not claimed_seat or claimed_seat[0]==seat:declare('seer' if m[1]=='预言家' else 'witch')
                continue
            m=OWN_LABEL.fullmatch(clause)
            if m and m[1]==seat:
                declare('seer' if m[2]=='预言家' else 'witch');continue
            # An explicit check may be followed by a separate comma result.
            # Do not accept "验2号，3号是狼人" as a report on either target.
            if active=='seer':
                m=MULTI.fullmatch(clause)
                if m:
                    for t in m[1].split('、'):record(t,m[2])
                    continue
                m=CHECK_ONLY.fullmatch(clause)
                if m and i<len(clauses):
                    result=RESULT.fullmatch(clauses[i])
                    if result and (not result[1] or result[1]==m[1]):
                        record(m[1],result[2]);i+=1;continue
                parts=clause.split('、')
                m=REPORT_HEAD.fullmatch(parts[0])
                if m and all(LIST_ITEM.fullmatch(part) for part in parts[1:]):
                    record(*m.groups())
                    for part in parts[1:]:record(*LIST_ITEM.fullmatch(part).groups())
                    continue
            m=SAVE.fullmatch(clause)
            if m:
                declare('witch');saved=m[1];continue
            if SAVED_PRONOUN.fullmatch(clause):previous_save=True;continue
            m=OWN_GOLD.fullmatch(clause); g=GOLD_FIRST.fullmatch(clause)
            if m or g:
                t,kind=m.groups() if m else (g[2],g[1])
                if t!=seat and kind!='查杀' and t not in anchors:anchors.append(t)
                if active=='seer' and kind in ('金水','查杀'):record(t,kind)
                if kind=='银水' and previous_save:declare('witch');saved=t
                continue
            m=SHORT_REPORT.fullmatch(clause)
            if m and active=='seer':record(*m.groups());continue
            if CANCEL_VOTE.fullmatch(clause):intents.clear();changed=True;continue
            m=CHANGE.fullmatch(clause); g=VOTE.fullmatch(clause) or APPEAL.fullmatch(clause)
            if m or g:
                if i<len(clauses) and ALTERNATIVE.match(clauses[i]):continue
                target=(m or g)[1]+'号'
                if m:intents.clear();changed=True
                if target!=seat:intents.add(target)
                continue
            if i<len(clauses) and ALTERNATIVE.match(clauses[i]):continue
            m=WITHDRAW.fullmatch(clause)
            if m:supports.pop(m[1],None);continue
            m=CHALLENGE.fullmatch(clause)
            if m:
                if m[1]!=seat:supports[m[1]]='challenge'
                continue
            m=SUPPORT.fullmatch(clause) or LEAN_SUPPORT.fullmatch(clause)
            if m:
                if m[1]!=seat:supports[m[1]]='support'
                continue
            m=SUSPECT.fullmatch(clause)
            if m and m[1]!=seat and m[1] not in suspects:suspects.append(m[1])
    return Signals(role,tuple(reports),next(iter(intents)) if len(intents)==1 else '',retract,saved,
                   tuple(t for t,k in supports.items() if k=='support'),tuple(t for t,k in supports.items() if k=='challenge'),tuple(anchors),changed,tuple(suspects))
