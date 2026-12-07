"""수색 랭킹·새 목격의 후보 배정·알림·발견 처리 (요청 처리 중에 바로 계산, 백그라운드 워커 없음)

검색어 임베딩(에지가 계산)이 있어야 랭킹·알림을 한다. 에지가 꺼져 있으면 수색은 "임베딩 대기"로 남는다.
"""
import logging
from collections import Counter
from datetime import timedelta

import numpy as np
from django.db import transaction
from django.utils import timezone

from . import scoring
from .embeddings import from_bytes
from .models import Candidate, CandidateSighting, CaseAlert, SearchCase, Sighting
from .scoring import conf

log = logging.getLogger(__name__)


# ---------------------------------------------------------------- 후보 범위 (시간 조건만)

def time_from(case):
    """후보 범위 시작 시각 = 실종 시각 − TIME_MARGIN_MIN. 실종 시각이 없으면 None (모든 기록)"""
    if not case.missing_time:
        return None
    return case.missing_time - timedelta(minutes=conf()['TIME_MARGIN_MIN'])


def time_pool(case):
    """후보 범위 안 기록 (SQL로 거름, t_best 순). 랭킹이 씀"""
    qs = Sighting.objects.select_related('camera').order_by('t_best', 'id')
    start = time_from(case)
    if start is not None:
        qs = qs.filter(t_best__gte=start)
    return list(qs)


def in_time(case, s):
    """기록 하나가 후보 범위 안인지. 새 목격 알림이 씀"""
    start = time_from(case)
    return start is None or s.t_best >= start


# ---------------------------------------------------------------- 점수

def score_one(case, s, q):
    """기록 하나의 (S, 속성 점수, 외형 점수, matched_attrs). 랭킹과 알림이 같이 씀

    q: 검색어 임베딩. 모델·차원이 다른 기록은 외형 점수 0
    """
    attr, matched = scoring.attr_score(case.query_attrs, s.attributes)
    img = 0.0
    if s.emb_model == case.query_emb_model and s.emb_dim == q.shape[0]:
        img = scoring.img_score(float(from_bytes(s.emb_image) @ q))
    return scoring.combine(attr, img), attr, img, matched


# ---------------------------------------------------------------- 같은 사람 판정 입력

def main_model(rows):
    """가장 많이 쓰인 (emb_model, emb_dim)"""
    cnt = Counter((s.emb_model, s.emb_dim) for s in rows)
    return cnt.most_common(1)[0][0] if cnt else (None, 0)


def person_arrays(rows, model, dim):
    """scoring.same_person 입력: 이미지 임베딩 행렬(모델·차원이 다르면 0벡터 = 비교 불가),
    기록별 (카메라 id, x, y, 트랙 시작 초, 트랙 끝 초), 속성"""
    emb = np.zeros((len(rows), dim), dtype=np.float32)
    for i, s in enumerate(rows):
        if s.emb_model == model and s.emb_dim == dim:
            emb[i] = from_bytes(s.emb_image)
    where = [(s.camera_id, s.camera.x, s.camera.y, s.t_start.timestamp(), s.t_end.timestamp()) for s in rows]
    return emb, where, [s.attributes for s in rows]


# ---------------------------------------------------------------- 랭킹

def rank_case(case):
    """후보 범위 → 기록별 점수 S → S 순서로 같은 사람 묶기 → 최고 S >= MIN_SCORE인 묶음을 전부 후보로 저장 (점수순)

    수색을 만들 때(검색어 임베딩 도착)와 "다시 검색" 때 처음부터 다시 묶음. 그 뒤 새 기록은 add_to_candidates가 이어 붙임.

    검색어 임베딩이 있어야 함 (없으면 부르지 않음). 저장한 후보 수 반환.
    """
    c = conf()
    q = from_bytes(case.query_emb)
    # 후보 범위 안 기록에 점수를 매기고 S 상위 GROUP_POOL개를 S 순서대로 묶음
    rows = time_pool(case)
    for s in rows:
        s.score, s.attr_score, s.emb_score, s.matched_attrs = score_one(case, s, q)
    rows = sorted(rows, key=lambda s: (-s.score, s.id))[:c['GROUP_POOL']]
    groups = [[rows[i] for i in g] for g in scoring.group_greedy(*person_arrays(rows, *main_model(rows)))]
    # 묶음은 첫 기록(= 묶음 최고 S) 순서로 생기므로 이미 점수순. 최고 S가 MIN_SCORE 미만이면 후보 아님 (다 빠지면 "유사 후보 없음")
    groups = [g for g in groups if g[0].score >= c['MIN_SCORE']]

    with transaction.atomic():
        case.candidates.all().delete()
        for r, g in enumerate(groups, start=1):
            best = g[0]
            cand = Candidate.objects.create(
                case=case, rank=r, score=round(best.score, 4), attr_score=round(best.attr_score or 0.0, 4),
                emb_score=round(best.emb_score, 4), matched_attrs=best.matched_attrs, rep_sighting=best)
            CandidateSighting.objects.bulk_create([CandidateSighting(candidate=cand, sighting=s) for s in g])
    return len(groups)


def set_query_embedding(case, emb_bytes, model, dim):
    """에지가 계산한 검색어 임베딩 저장 → 바로 랭킹 (에지가 꺼져 있던 동안 기다린 수색도 이때 처리). 후보 수 반환"""
    with transaction.atomic():
        case.query_emb = emb_bytes
        case.query_emb_model = model
        case.query_emb_dim = dim
        case.emb_status = 'ready'
        case.save(update_fields=['query_emb', 'query_emb_model', 'query_emb_dim', 'emb_status'])
        return rank_case(case)


# ---------------------------------------------------------------- 수색 끝내기

def end_case(case, status):
    """found(이 사람 맞음) 또는 closed(찾지 못함). 끝난 수색은 읽기만 가능하고 새 알림도 안 생김"""
    case.status = status
    case.closed_at = timezone.now()
    case.save(update_fields=['status', 'closed_at'])


def confirm_candidate(cand):
    """이 사람 맞음: 이 후보만 confirmed로 표시하고 수색을 발견(found)으로 끝냄"""
    with transaction.atomic():
        cand.case.candidates.exclude(pk=cand.pk).update(confirmed=False)
        cand.confirmed = True
        cand.save(update_fields=['confirmed'])
        end_case(cand.case, 'found')


# ---------------------------------------------------------------- 새 목격 → 후보 배정·알림

def set_best(cand, s, score, attr, img, matched):
    """후보의 대표 기록·점수를 이 기록으로 (후보 점수 = 묶음 최고 S)"""
    cand.score, cand.attr_score, cand.emb_score = round(score, 4), round(attr or 0.0, 4), round(img, 4)
    cand.matched_attrs, cand.rep_sighting = matched, s


def renumber(case):
    """후보 순위를 점수순으로 다시 매김"""
    cands = list(case.candidates.order_by('-score', 'id'))
    for r, cand in enumerate(cands, start=1):
        cand.rank = r
    Candidate.objects.bulk_update(cands, ['rank'])


def add_to_candidates(case, s, score, attr, img, matched):
    """새 기록을 이 수색의 후보에 넣음: 점수 높은 후보부터 같은 사람 규칙(랭킹 때와 같음)으로 붙여 보고,
    붙을 후보가 없으면 새 후보(새 사람). 순위를 다시 매기고 기록이 들어간 후보를 반환"""
    cands = list(case.candidates.prefetch_related('links__sighting__camera').order_by('rank'))
    target = None
    for cand in cands:
        group = [link.sighting for link in cand.links.all()]
        if any(g.pk == s.pk for g in group):  # 이미 들어 있음 (긴 트랙 재전송)
            target = cand
            break
        rows = group + [s]
        if scoring.same_person(len(group), list(range(len(group))), *person_arrays(rows, *main_model(rows))):
            CandidateSighting.objects.create(candidate=cand, sighting=s)
            target = cand
            break
    if target is None:
        target = Candidate(case=case, rank=len(cands) + 1)
        set_best(target, s, score, attr, img, matched)
        target.save()
        CandidateSighting.objects.create(candidate=target, sighting=s)
    elif round(score, 4) > target.score:
        set_best(target, s, score, attr, img, matched)
        target.save(update_fields=['score', 'attr_score', 'emb_score', 'matched_attrs', 'rep_sighting'])
    renumber(case)
    return target


def on_new_sighting(s):
    """목격 기록이 올라올 때마다(새 기록·긴 트랙 갱신) 진행 중이고 검색어 임베딩이 있는 수색마다:
    후보 범위 안이고 S >= MIN_SCORE면 후보에 배정, S >= ALERT_SCORE면 알림 → 새로 만든 알림 목록 반환

    알림이 온 기록은 항상 후보 목록에 있다 (ALERT_SCORE >= MIN_SCORE).
    """
    c = conf()
    created = []
    for case in SearchCase.objects.filter(status='active', emb_status='ready'):
        try:
            if not in_time(case, s):
                continue
            score, attr, img, matched = score_one(case, s, from_bytes(case.query_emb))
            if score < c['MIN_SCORE']:
                continue
            with transaction.atomic():
                add_to_candidates(case, s, score, attr, img, matched)
                if score >= c['ALERT_SCORE']:
                    alert, new = CaseAlert.objects.get_or_create(case=case, sighting=s,
                                                                 defaults={'score': round(score, 4)})
                    if new:
                        created.append(alert)
        except Exception:  # 수색 하나의 계산 실패가 업로드를 막지 않도록
            log.exception('candidate/alert update failed: case=%s sighting=%s', case.pk, s.pk)
    return created


def alert_candidates(alerts):
    """알림마다 그 기록이 들어간 후보 id ({알림 id: 후보 id}, 다시 검색으로 빠졌으면 없음)"""
    keys = {(a.case_id, a.sighting_id): a.pk for a in alerts}
    links = CandidateSighting.objects.filter(candidate__case_id__in={a.case_id for a in alerts},
                                             sighting_id__in={a.sighting_id for a in alerts})
    out = {}
    for case_id, sighting_id, cand_id in links.values_list('candidate__case_id', 'sighting_id', 'candidate_id'):
        if (case_id, sighting_id) in keys:
            out[keys[(case_id, sighting_id)]] = cand_id
    return out


# ---------------------------------------------------------------- 긴 트랙 재전송 (upsert)

# 품질이 더 좋은 베스트샷이 오면 통째로 바꾸는 필드
BEST_SHOT_FIELDS = ('t_best', 'frame_idx', 'frame_w', 'frame_h', 'bbox', 'attributes', 'description_ko',
                    'sentence_en', 'yolo_items', 'quality', 'emb_model', 'emb_dim', 'emb_image')


def upsert_track(s, data):
    """같은 (edge_id, track_id) 재전송: 구간은 넓히고, quality가 더 높을 때만 베스트샷 교체 → 교체 여부 반환"""
    s.t_start = min(s.t_start, data['t_start'])
    s.t_end = max(s.t_end, data['t_end'])
    new_q = data.get('quality')
    better = new_q is not None and (s.quality is None or new_q > s.quality)
    old_files = []
    if better:
        for f in BEST_SHOT_FIELDS:
            setattr(s, f, data.get(f))
        old_files = [s.image.name, s.frame_image.name]
        s.image.save(data['image'].name, data['image'], save=False)
        s.frame_image.save(data['frame_image'].name, data['frame_image'], save=False)
    s.save()
    # 옛 크롭·프레임 파일 삭제 (새 파일 저장 후)
    for name in old_files:
        if name and name not in (s.image.name, s.frame_image.name):
            s.image.storage.delete(name)
    return better


# ---------------------------------------------------------------- 동선

def route_links(cand):
    return list(cand.links.select_related('sighting__camera').order_by('sighting__t_best', 'sighting_id'))
