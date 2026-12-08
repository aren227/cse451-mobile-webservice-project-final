"""검색 점수(인상착의 중 맞은 비율)와 같은 사람 판정 (DB 없이 계산, 조정값은 이동 가능 조건뿐)"""
import math

from django.conf import settings

from .vocab import FIELDS, get_vocab


def conf():
    return settings.SEARCH_CONFIG


# ---------------------------------------------------------------- 속성 점수 (조정값 없음)

def attr_sim(field, q, s):
    """검색어 값 q와 목격 값 s → (점수, match/mismatch/unknown). 같으면 1, 다르거나 unknown이면 0 (부분 점수 없음)"""
    if s in (None, '', get_vocab()['unknown_value']):
        return 0.0, 'unknown'
    return (1.0, 'match') if q == s else (0.0, 'mismatch')


def specified(query_attrs):
    """검색어에서 지정된 필드만 (null·unknown 제외)"""
    unknown = get_vocab()['unknown_value']
    return {f: v for f, v in (query_attrs or {}).items() if v not in (None, '', unknown)}


def attr_score(query_attrs, attrs):
    """지정한 항목 중 목격 값이 똑같은 항목의 비율 → (점수 또는 None, matched_attrs). 항목별 가중치 없음

    지정한 항목이 하나도 없으면 점수는 None.
    """
    matched = {f: attr_sim(f, q, (attrs or {}).get(f))[1] for f, q in specified(query_attrs).items()}
    if not matched:
        return None, matched
    return sum(v == 'match' for v in matched.values()) / len(matched), matched


def score(query_attrs, attrs):
    """기록 하나의 검색 점수 S = 지정한 항목 중 맞은 비율 (0~1) → (S, matched_attrs). 지정한 항목이 없으면 0"""
    s, matched = attr_score(query_attrs, attrs)
    return (s or 0.0), matched


# ---------------------------------------------------------------- 같은 사람 판정 (동선 묶기)

def feasible(a, b):
    """두 기록이 같은 사람일 수 있는지. a, b = (카메라 id, x, y, 트랙 시작 초, 트랙 끝 초)

    - 같은 카메라에서 시간이 겹치는 두 트랙 = 동시에 보인 두 사람 → 아님
    - 그 밖: 카메라 거리 <= V_MAX·V_SLACK·(두 트랙 사이 빈 시간) + D_SLACK_M
      (빈 시간 = 앞 트랙이 끝나고 다음 트랙이 시작할 때까지, 겹치면 0 → 가까운 카메라만 가능)
    """
    cam1, x1, y1, s1, e1 = a
    cam2, x2, y2, s2, e2 = b
    gap = max(0.0, s2 - e1, s1 - e2)
    if cam1 == cam2:
        return gap > 0
    c = conf()
    return math.hypot(x1 - x2, y1 - y2) <= c['V_MAX'] * c['V_SLACK'] * gap + c['D_SLACK_M']


def same_attributes(a, b):
    """VLM 인상착의 9개가 모두 같은지 (unknown도 값 하나로 봄: 한쪽만 unknown이면 다름)"""
    return all((a or {}).get(f) == (b or {}).get(f) for f in FIELDS)


def same_person(i, group, where, attrs):
    """같은 사람 규칙 (조정값 없음): 묶음의 모든 기록과 인상착의 9개가 모두 같고 이동 가능

    사진 유사도·속성 일치도 기준값을 쓰지 않는다. 한계: VLM이 서로 다른 사람을 똑같이 묘사하면 같은 사람으로 묶임.
    where: 기록별 (카메라 id, x, y, 트랙 시작 초, 트랙 끝 초), attrs: 기록별 attributes
    """
    return all(same_attributes(attrs[i], attrs[j]) and feasible(where[i], where[j]) for j in group)


def group_greedy(where, attrs):
    """입력 순서(S 높은 순)대로: 같은 사람 규칙을 통과하는 첫 묶음에 넣고, 없으면 새 묶음 → 묶음별 인덱스 목록"""
    groups = []
    for i in range(len(attrs)):
        g = next((g for g in groups if same_person(i, g, where, attrs)), None)
        if g is None:
            groups.append([i])
        else:
            g.append(i)
    return groups
