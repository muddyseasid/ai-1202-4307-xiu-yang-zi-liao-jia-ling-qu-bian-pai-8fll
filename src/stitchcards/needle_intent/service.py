from .contracts import SearchTerms, normalized
from .rewrite import expand, extract_focus, signed_terms, tokens
from ..primitives import Problem, key


ELLIPSIS = ('','呢','那这个呢','还有呢','同前','同一项','what about it')


def follow_step(frame, previous, latest):
    if not frame.follows:
        return None
    if frame.follows==frame.request:
        raise Problem('SELF_REFERENCE','follows',409)
    if previous is not None:
        if previous['edition']<=latest:
            return previous['question'] if frame.question.casefold() in ELLIPSIS else None
        raise Problem('FOLLOW_UP_EDITION_MISMATCH','follows',409)
    raise Problem('UNKNOWN_PREVIOUS_REQUEST','follows',404)


def claimable_rows(rows, actor, at, facts):
    level = facts.get('level')
    families = facts.get('families')
    wanted = set(families) if isinstance(families, list) and all(isinstance(item, str) for item in families) else None
    kit = facts.get('include_kit')
    picked = []
    for row in rows:
        fields = row['fields']
        if row['market'] != actor.market or not row['opens'] <= at < row['closes']:
            continue
        if not actor.permits(row['audience']) or not fields['stock']:
            continue
        if type(level) is int and fields['level'] != level:
            continue
        if wanted and not wanted.intersection(fields['families']):
            continue
        if kit is False and fields['kit']:
            continue
        picked.append(row)
    return picked


def sense_support(rows):
    if not rows:
        return None
    texts = tuple(normalized(' '.join([row['label'], row['body'], *row['tags']])) for row in rows)

    def support(target):
        terms = tokens(target)
        if not terms:
            return False
        return any(all(term in text for term in terms) for text in texts)

    return support


def prepare(frame, edition, previous=None):
    restored = follow_step(frame,previous,edition.number)
    shown = frame.question if restored is None else restored
    if shown=='':
        raise Problem('EMPTY_SEARCH','query')
    stripped, options = extract_focus(shown,frame.facts)
    default = options.get('locale','any')
    support = sense_support(claimable_rows(edition.rows.values(),frame.actor,frame.at,options))
    rendered, hits = expand(stripped,edition.aliases,key(default,'locale'),frame.at,support)
    groups = signed_terms(rendered)
    senses = tuple(tokens(span.replacement) for span in hits)
    return SearchTerms(edition.number,edition.stamp,shown,rendered,*groups,hits,restored is not None,options,senses)
