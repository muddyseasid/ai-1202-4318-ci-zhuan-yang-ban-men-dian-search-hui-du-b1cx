import unicodedata
from ..primitives import integer, key, real
from string import ascii_lowercase, digits
import re

from .contracts import Span, normalize_with_offsets, normalized
from ..primitives import Problem


WORDS = re.compile(r'[\u3400-\u9fff]+|[a-z0-9]+(?:[.:-][a-z0-9]+)*|[^\W_\u3400-\u9fff]+', re.UNICODE)
FILLERS = frozenset({'找', '查', '问', '看', '借', '办', '调', '配', '约', '还有呢', '同前', '呢', 'where', 'please'})

# 每次查询最多由词典扩词引入的词元数；查询中明确输入的词元不参与截断。
EXPANSION_BUDGET = 8


def tokens(value):
    return tuple(dict.fromkeys(word.group(0) for word in WORDS.finditer(normalized(value))
                               if word.group(0) not in FILLERS))


from bisect import bisect_right


def boundaries(source):
    blocked = re.finditer(r'(?<![^\s；;,，、])(?:[-!]|排除:)[^\s；;,，、]+',source)
    cursor = 0
    for negative in blocked:
        if negative.start()>cursor:
            yield cursor,negative.start()
        cursor = negative.end()
    if cursor < len(source):
        yield cursor,len(source)


def candidates(aliases, query, locale, at, facts):
    included = tuple(boundaries(query))
    emitted = set()
    for rule in aliases:
        if at < rule['from'] or at>=rule['until'] or rule['locale'] not in ('any',locale):
            continue
        scope = rule.get('when')
        if scope is not None and any(facts.get(name)!=want for name,want in scope.items()):
            continue
        title = normalized(rule['term'])
        if not title:
            continue
        constraint = re.compile(('(?<![a-z0-9])' if title[0] in ascii_lowercase+digits else '')+re.escape(title)+
                                ('(?![a-z0-9])' if title[-1] in ascii_lowercase+digits else ''))
        for possible in constraint.finditer(query):
            left,right = possible.span()
            if any(begin<=left and right<=stop for begin,stop in included):
                evidence = (left,right,normalized(rule['target']),2*rule['priority']+(rule['locale']==locale!='any'),scope is not None)
                if evidence not in emitted:
                    emitted.add(evidence)
                    yield evidence


def select_matches(options):
    # Reserve phrase spans from left to right, taking the longest at each point.
    # Every sense of a reserved span stays a rewrite candidate.
    spans = {}
    for option in options:
        spans.setdefault(option[:2],[]).append(option)
    chosen = []
    consumed = 0
    for start,stop in sorted(spans,key=lambda span:(span[0],-(span[1]-span[0]))):
        if start>=consumed:
            chosen.extend(spans[start,stop])
            consumed = stop
    return tuple(chosen)


def within_budget(marked):
    # Scene-matched senses rank first, then priority; a sense is taken whole or dropped.
    ranked = sorted(marked,key=lambda row:(not row[4],-row[3],row[0],row[2]))
    accepted, spent, seen = [], 0, set()
    for option in ranked:
        identity = (option[0],option[1],option[2])
        if identity in seen:
            continue
        cost = len(tokens(option[2]))
        if spent+cost>EXPANSION_BUDGET:
            continue
        seen.add(identity)
        accepted.append(option)
        spent += cost
    return tuple(accepted)


def expand(raw, aliases, locale, at, facts):
    phrase, positions = normalize_with_offsets(raw)
    marked = within_budget(select_matches(tuple(candidates(aliases,phrase,locale,at,facts))))
    spans = {}
    for option in marked:
        spans.setdefault(option[:2],[]).append(option)
    rendered, recorded = [], []
    old = 0
    for a,b in sorted(spans):
        left,right = positions[a][0],positions[b-1][1]
        if left >= old:
            surface = raw[left:right]
            recorded.extend(Span(left,right,surface,value,weight) for _,_,value,weight,_ in spans[a,b])
            rendered.append(raw[old:left]+' '+' '.join(option[2] for option in spans[a,b])+' ')
            old = right
    rendered.append(raw[old:])
    final = ' '.join(''.join(rendered).split())
    if len(final)>640:
        raise Problem('QUERY_EXPANSION_TOO_LARGE')
    return final,tuple(recorded)


def signed_terms(value):
    inclusion, exclusions = {}, {}
    for clause in re.finditer(r'[^\s；;,，、]+',value):
        item = clause[0]
        stripped = item.removeprefix('排除:')
        negative = stripped != item or item[:1] in ('-','!')
        destination = exclusions if negative else inclusion
        for word in tokens(stripped.lstrip('-!') if negative else item):
            destination[word] = None
    return tuple(inclusion),tuple(exclusions)

INLINE_FOCUS = re.compile(r'(?<!\S)饰面=([^，；、,;\s]+)')


def extract_focus(body, facts):
    qualifier = None
    filtered = dict(facts)
    for occurrence in INLINE_FOCUS.finditer(body):
        value = unicodedata.normalize('NFKC',occurrence[1])
        try:
            parsed = key(value, 'finish')
        except (ValueError, OverflowError):
            raise Problem('INVALID_INLINE_FINISH', 'finish') from None
        if qualifier is not None and qualifier != parsed:
            raise Problem('CONFLICTING_INLINE_FINISH', 'finish')
        qualifier = parsed
    if qualifier is not None:
        if 'finish' in filtered and filtered['finish'] != qualifier:
            raise Problem('CONFLICTING_INLINE_FINISH', 'finish')
        filtered['finish'] = qualifier
    masked = INLINE_FOCUS.sub(lambda match: ' '*len(match[0]),body)
    return masked, filtered
