"""Narrow, provenance-sensitive public recognition, not semantic ground truth."""
import re
import unicodedata
from dataclasses import dataclass
from arena.game import SEATS

QUOTE = re.compile(r'“[^”]*”|「[^」]*」|『[^』]*』|"[^"]*"|‘[^’]*’')
CLAIM = re.compile(r'(?:^|[,，;；:：])\s*(?:我(?:本人)?(?:是|才是|就是真|是真|认|跳)?\s*(?:[1-6]号\s*[,，]?\s*)?|本人(?:是)?\s*|[1-6]号\s*[,，:]\s*)(?:真)?(预言家|女巫)(?:身份|牌)?(?=$|[,，。!！:：\s])')
REPORT = re.compile(r'(?:昨晚|昨夜|首夜|第一晚|第一夜|第[1-4一二三四][夜晚]|我|已经|已|再次|先)?\s*(?:查验过|查验|查了|验了|验过|首验|验)\s*([1-6]号)\s*[,，:：]?\s*(?:(?:结果|身份)(?:是|为|显示)?\s*[:：]?\s*|是|为)?\s*(不是狼人|非狼人|狼人|好人|金水|查杀)(?!嫌疑|概率|可能)')
DIRECT = re.compile(r'^\s*([1-6]号)\s*(?:是|为|[:：])\s*(不是狼人|非狼人|狼人|好人|金水|查杀)\s*$')
LIST_REPORT = re.compile(r'^\s*、\s*([1-6]号)\s*(?:是|为|[:：])\s*(不是狼人|非狼人|狼人|好人|金水|查杀)(?!嫌疑|概率|可能)')
CONDITIONAL = re.compile(r'如果|假如|假设|倘若|若|除非|否则|可能|据说|不确定')
ATTRIBUTED = re.compile(r'(?:[1-6]号|他|她|对方|别人|有人)\s*(?:说|称|自称|报|声称|表示|宣称|跳|查验|验)|转述|引用|听说|所谓')
UNSAFE = re.compile(CONDITIONAL.pattern+'|'+ATTRIBUTED.pattern+'|反驳|质疑|不是预言家|(?:我|本人)(?:没|没有|未|不曾)(?:查验|查|验)')
RETRACT = re.compile(r'^(?:我(?:现在)?(?:撤回|取消|放弃|不再|不是).{0,8}预言家|我退水|我撤回女巫身份)')
SAVE = re.compile(r'(?:我(?:昨晚|首夜|昨夜)?(?:(?:用了解药|用解药)救了?|救了|救下)|(?:昨晚|首夜)我(?:用解药救了?|救了|救下))\s*([1-6]号)')
SAVE_SELF = re.compile(r'我(?:昨晚|首夜|昨夜)?(?:用了解药|用解药|救了|救下)')
SILVER = re.compile(r'([1-6]号)是我(?:的)?银水')
VOTE = re.compile(r'(?:^|[,，;；:：])\s*(?:'
    r'我(?:今天|本轮|这轮|现在)?(?:更|暂时|暂定)?(?:倾向|建议|决定|会|要|准备)?(?:今天|本轮|这轮)?(?:集中|统一|优先|先|主)?(?:投票给|投给|投|出|票给|归票|归)'
    r'|(?:今天|本轮|这轮)(?:我|请(?:大家|好人|村民|全员)?|建议(?:大家|好人)?|优先)?(?:集中|统一|优先|先|全票)*(?:投票给|投给|投|出|归票|归)' 
    r'|(?:暂定|当前|本轮|今天)?主票(?:给|投给|投)?|(?:请(?:大家|好人|村民)|建议(?:大家|好人)?)(?:集中|统一|优先|先|全票)*(?:投|出|归票)|全票出|改投|转投)\s*[:：]?\s*([1-6])号?(?=$|[,，。.!！;；\s]|避免|请|以|但|或|和|、)')
ALTERNATIVE = re.compile(r'^\s*[,，]?\s*(?:或(?:者)?|还是|与|和|、|/|以及|前提是|条件是|除非)')
SUPPORT = re.compile(
    r'(?:我|本人)?\s*(?:更?倾向(?:于)?|站边|支持|信任|相信|认可|认同|跟随|跟票|听从|同意(?:其)?归票)\s*([1-6]号)'
)
CHALLENGE = re.compile(
    r'(?:我|本人)?\s*(?:不信|不认可|不相信|质疑|怀疑|反对|否定|踩|点踩|不站边)\s*([1-6]号)'
)
THIRD_PARTY = re.compile(r'(?:[1-6]号|他|她|对方|别人|有人)\s*(?:明显|一直|刚刚|也|就|很|更|在)?\s*$')
ANCHOR = re.compile(r'([1-6]号)\s*(?:是|为)?\s*(?:我的)?(?:金水|银水)')

@dataclass(frozen=True)
class Signals:
    role: str = ''
    reports: tuple = ()
    intent: str = ''
    retract: bool = False
    saved: str = ''
    supports: tuple = ()
    challenges: tuple = ()
    anchors: tuple = ()
    vote_change: bool = False
    identity_suspects: tuple = ()


def parse(text, previous='', day=None, seat=None, *, contextual=False):
    """Do not count conditional/quoted/attributed phrases as own reports.

    Deliberately abstains on ambiguous report or vote language. A prefix
    claiming a different seat is not an identity source.
    """
    if contextual:
        from .contextual_signals import parse_contextual
        return parse_contextual(text, previous, day, seat)
    text = QUOTE.sub('〔引语〕', unicodedata.normalize('NFKC', text or ''))
    prefix=re.match(r'^\s*([1-6]号)(?:发言)?\s*[:：]\s*',text)
    if prefix:
        if seat and prefix[1]!=seat:return Signals()
        text=text[prefix.end():]
    role='';reports=[];retract=False;saved='';intents=set();supports=[];challenges=[];anchors=[];changed=False
    def record(target,side):
        item=(target,'wolf' if side in ('狼人','查杀') else 'good')
        if item not in reports:reports.append(item)
    for sentence in re.split(r'[。！!\n]',text):
        sentence=sentence.strip()
        if not sentence or '?' in sentence or '？' in sentence:continue
        if RETRACT.search(sentence):retract=True;role='';reports=[];previous='';continue
        for m in CLAIM.finditer(sentence):
            if not (CONDITIONAL.search(sentence[:m.start()]) or ATTRIBUTED.search(sentence[:m.start()])):
                role={'预言家':'seer','女巫':'witch'}[m[1]];retract=False
        if (role or previous)=='seer' and not retract:
            for p in (REPORT,DIRECT):
                for m in p.finditer(sentence):
                    if UNSAFE.search(sentence[:m.end()]):continue
                    record(*m.groups());rest=sentence[m.end():]
                    while True:
                        follow=LIST_REPORT.match(rest)
                        if not follow:break
                        record(*follow.groups());rest=rest[follow.end():]
        # A first-person concrete save is an implicit witch declaration, still
        # unverified. Avoid interpreting third-person save explanations.
        for m in SAVE.finditer(sentence):
            if not UNSAFE.search(sentence[:m.end()]):role='witch';saved=m[1];retract=False
        m=SILVER.search(sentence)
        if m and SAVE_SELF.search(sentence[:m.start()]) and not UNSAFE.search(sentence[:m.end()]):role='witch';saved=m[1];retract=False
        if contextual and re.match(r'^(?:我)?(?:撤回|取消|收回)(?:之前的|原来的|我的)?(?:主票|归票|票向)',sentence):
            intents.clear()
            changed=True
        for m in VOTE.finditer(sentence):
            before=sentence[:m.start()];after=sentence[m.end():]
            if CONDITIONAL.search(before) or ATTRIBUTED.search(before) or ALTERNATIVE.match(after):continue
            if re.search(r'昨天|上一轮|上轮|前天',m[0]):continue
            target=m[1]+'号'
            if contextual and re.match(r'\s*(?:改投|转投)',m[0].lstrip(',，;；:：')):
                intents.clear()
                changed=True
            if target!=seat:intents.add(target)
    return Signals(role,tuple(reports),next(iter(intents)) if len(intents)==1 else '',retract,saved,
                   tuple(supports),tuple(challenges),tuple(anchors),changed)
