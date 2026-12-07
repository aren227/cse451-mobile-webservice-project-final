"""검색 점수와 같은 사람 판정 (DB 없이 numpy만 사용)"""
from functools import lru_cache

import numpy as np
from django.conf import settings

from .vocab import COLOR_FIELDS, get_vocab


def conf():
    return settings.SEARCH_CONFIG


# ---------------------------------------------------------------- 속성 점수

@lru_cache(maxsize=1)
def _sim_table():
    """(표 이름, a, b) → 부분 점수 (대칭)"""
    table = {}
    for key, rows in get_vocab()['similarity'].items():
        if not isinstance(rows, list):
            continue
        for a, b, v in rows:
            table[(key, a, b)] = float(v)
            table[(key, b, a)] = float(v)
    return table


def attr_weights():
    return conf().get('ATTR_WEIGHTS') or get_vocab()['score_weights']


def attr_sim(field, q, s):
    """검색어 값 q와 목격 값 s의 유사도 → (점수, match/partial/mismatch/unknown)"""
    vocab = get_vocab()
    if s in (None, '', vocab['unknown_value']):
        return float(vocab['similarity']['unknown_score']), 'unknown'
    if q == s:
        return 1.0, 'match'
    key = 'colors' if field in COLOR_FIELDS else field
    v = _sim_table().get((key, q, s), 0.0)
    return (v, 'partial') if v > 0 else (0.0, 'mismatch')


def specified(query_attrs):
    """검색어에서 지정된 필드만 (null·unknown 제외)"""
    unknown = get_vocab()['unknown_value']
    return {f: v for f, v in (query_attrs or {}).items() if v not in (None, '', unknown)}


def attr_score(query_attrs, attrs):
    """지정된 속성의 가중 평균 → (점수 또는 None, matched_attrs)

    가중치가 있는 지정 필드가 하나도 없으면 점수는 None (속성 항목을 빼고 계산).
    """
    weights = attr_weights()
    num = den = 0.0
    matched = {}
    for f, q in specified(query_attrs).items():
        sim, label = attr_sim(f, q, (attrs or {}).get(f))
        matched[f] = label
        w = float(weights.get(f, 0.0))
        num += w * sim
        den += w
    return (num / den if den > 0 else None), matched


# ---------------------------------------------------------------- 외형 점수·합친 점수

def img_score(cos):
    """cos(검색어, 크롭 이미지) → 0~1: 고정 구간 [COS_LO, COS_HI]를 0~1로 늘리고 밖은 자름"""
    c = conf()
    return float(np.clip((cos - c['COS_LO']) / (c['COS_HI'] - c['COS_LO']), 0.0, 1.0))


def combine(attr, img):
    """S = (W_ATTR·attr + W_IMG·img) / (W_ATTR + W_IMG). 지정한 속성이 하나도 없으면(attr None) S = img"""
    c = conf()
    if attr is None:
        return img
    return (c['W_ATTR'] * attr + c['W_IMG'] * img) / (c['W_ATTR'] + c['W_IMG'])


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
    return float(np.hypot(x1 - x2, y1 - y2)) <= c['V_MAX'] * c['V_SLACK'] * gap + c['D_SLACK_M']


def mean_cos(i, group, emb):
    """기록 i와 묶음 group(인덱스 목록)의 평균 외형(정규화)의 코사인"""
    m = emb[group].mean(0)
    n = float(np.linalg.norm(m))
    return float(emb[i] @ m) / n if n > 1e-6 else 0.0


def attr_agree(a, b):
    """두 기록의 속성 일치도: a를 검색어처럼 보고 b와 attr_score (a가 전부 unknown이면 0)"""
    return attr_score(a, b)[0] or 0.0


def same_person(i, group, emb, where, attrs):
    """같은 사람 규칙: 묶음 평균 외형과 코사인 >= SAME_PERSON_COS, 그리고 묶음의 모든 기록과
    속성 일치도 >= SAME_PERSON_ATTR · 이동 가능

    사진만으로는 같은 옷을 입은 다른 사람이 섞인다 (S1 측정: 후보 하나에 최대 11명) → VLM 속성으로 한 번 더 거름.
    emb: (n, d) L2 정규화 이미지 임베딩. 비교할 수 없는 기록(모델·차원이 다름)은 0벡터라 어디에도 안 들어감
    where: 기록별 (카메라 id, x, y, 트랙 시작 초, 트랙 끝 초), attrs: 기록별 attributes
    """
    c = conf()
    return (mean_cos(i, group, emb) >= c['SAME_PERSON_COS']
            and all(attr_agree(attrs[i], attrs[j]) >= c['SAME_PERSON_ATTR']
                    and feasible(where[i], where[j]) for j in group))


def group_greedy(emb, where, attrs):
    """입력 순서(S 높은 순)대로: 같은 사람 규칙을 통과하는 첫 묶음에 넣고, 없으면 새 묶음 → 묶음별 인덱스 목록"""
    groups = []
    for i in range(len(emb)):
        g = next((g for g in groups if same_person(i, g, emb, where, attrs)), None)
        if g is None:
            groups.append([i])
        else:
            g.append(i)
    return groups
