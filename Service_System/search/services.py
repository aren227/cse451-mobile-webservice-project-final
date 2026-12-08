"""수색 랭킹·새 목격의 후보 배정(= 알림)·발견 처리 (요청 처리 중에 바로 계산, 백그라운드 워커 없음)

수색을 만들면 그 자리에서 랭킹하고, 그 뒤 올라오는 목격은 on_new_sighting이 후보에 이어 붙인다.
"""
import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from . import scoring
from .models import Candidate, CandidateSighting, SearchCase, Sighting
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

def score_one(case, s):
    """기록 하나의 (S, matched_attrs). 랭킹과 알림이 같이 씀"""
    return scoring.score(case.query_attrs, s.attributes)


def order_key(s):
    """랭킹 순서: S 높은 순, 같으면 최근 목격 먼저"""
    return -s.score, -s.t_best.timestamp(), -s.id


# ---------------------------------------------------------------- 같은 사람 판정 입력

def person_arrays(rows):
    """scoring.same_person 입력: 기록별 (카메라 id, x, y, 트랙 시작 초, 트랙 끝 초), 속성"""
    where = [(s.camera_id, s.camera.x, s.camera.y, s.t_start.timestamp(), s.t_end.timestamp()) for s in rows]
    return where, [s.attributes for s in rows]


# ---------------------------------------------------------------- 랭킹

def rank_case(case):
    """후보 범위 → 기록별 점수 S → S 순서로 같은 사람 묶기 → 최고 S >= MIN_SCORE인 묶음을 전부 후보로 저장 (점수순)

    수색을 만들 때 한 번 (그때까지 쌓인 기록). 그 뒤 새 기록은 on_new_sighting이 이어 붙임. 저장한 후보 수 반환.
    """
    c = conf()
    # 후보 범위 안 기록에 점수를 매기고 S 상위 GROUP_POOL개를 S 순서(같으면 최근 먼저)대로 묶음
    rows = time_pool(case)
    for s in rows:
        s.score, s.matched_attrs = score_one(case, s)
    rows = sorted(rows, key=order_key)[:c['GROUP_POOL']]
    groups = [[rows[i] for i in g] for g in scoring.group_greedy(*person_arrays(rows))]
    # 묶음은 첫 기록(= 묶음 최고 S) 순서로 생기므로 이미 점수순. 최고 S가 MIN_SCORE 미만이면 후보 아님 (다 빠지면 "유사 후보 없음")
    groups = [g for g in groups if g[0].score >= c['MIN_SCORE']]

    with transaction.atomic():
        case.candidates.all().delete()
        for r, g in enumerate(groups, start=1):
            best = g[0]
            cand = Candidate.objects.create(case=case, rank=r, score=round(best.score, 4),
                                            matched_attrs=best.matched_attrs, rep_sighting=best)
            CandidateSighting.objects.bulk_create(
                [CandidateSighting(candidate=cand, sighting=s, score=round(s.score, 4)) for s in g])
    return len(groups)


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


# ---------------------------------------------------------------- 새 목격 → 후보 배정 (= 알림)

def set_best(cand, s, score, matched):
    """후보의 대표 기록·점수를 이 기록으로 (후보 점수 = 묶음 최고 S)"""
    cand.score, cand.matched_attrs, cand.rep_sighting = round(score, 4), matched, s


def beats_best(cand, s, score):
    """이 기록이 후보의 대표 기록보다 앞서는지 (랭킹 순서와 같게: S 높은 순, 같으면 최근 목격)"""
    score, rep = round(score, 4), cand.rep_sighting
    if score != cand.score:
        return score > cand.score
    return rep is None or (s.t_best, s.pk) >= (rep.t_best, rep.pk)


def renumber(case):
    """후보 순위를 다시 매김 (점수순, 같으면 대표 기록이 최근인 후보 먼저)"""
    cands = list(case.candidates.order_by('-score', '-rep_sighting__t_best', '-rep_sighting_id', 'id'))
    for r, cand in enumerate(cands, start=1):
        cand.rank = r
    Candidate.objects.bulk_update(cands, ['rank'])


def joins(cand, s):
    """같은 사람 규칙(랭킹 때와 같음)으로 기록 s가 이 후보(묶음)에 붙을 수 있는지"""
    group = [x.sighting for x in cand.links.all()]
    return scoring.same_person(len(group), list(range(len(group))), *person_arrays(group + [s]))


def add_to_candidates(case, s, score, matched):
    """새 기록을 이 수색의 후보에 넣음: 점수 높은 후보부터 붙여 보고, 붙을 후보가 없으면 새 후보(새 사람).
    순위를 다시 매김 → 새로 만든 연결(= 알림). 이미 들어 있던 기록(긴 트랙 재전송)이면 점수만 갱신하고 None"""
    cands = list(case.candidates.prefetch_related('links__sighting__camera').order_by('rank'))
    link = None
    old = next(((cand, x) for cand in cands for x in cand.links.all() if x.sighting_id == s.pk), None)
    if old is not None:
        target, old_link = old
        old_link.score = round(score, 4)
        old_link.save(update_fields=['score'])
    else:
        target = next((cand for cand in cands if joins(cand, s)), None)
        if target is None:
            target = Candidate(case=case, rank=len(cands) + 1)
            set_best(target, s, score, matched)
            target.save()
        link = CandidateSighting.objects.create(candidate=target, sighting=s, score=round(score, 4), live=True)
    if beats_best(target, s, score):
        set_best(target, s, score, matched)
        target.save(update_fields=['score', 'matched_attrs', 'rep_sighting'])
    renumber(case)
    return link


def on_new_sighting(s):
    """목격 기록이 올라올 때마다(새 기록·긴 트랙 갱신) 진행 중인 수색마다:
    후보 범위 안이고 S >= MIN_SCORE면 후보에 붙임 → 새로 붙은 연결(live) = 알림. 새 알림 목록 반환"""
    c = conf()
    created = []
    for case in SearchCase.objects.filter(status='active'):
        try:
            if not in_time(case, s):
                continue
            score, matched = score_one(case, s)
            if score < c['MIN_SCORE']:
                continue
            with transaction.atomic():
                link = add_to_candidates(case, s, score, matched)
            if link is not None:
                created.append(link)
        except Exception:  # 수색 하나의 계산 실패가 업로드를 막지 않도록
            log.exception('candidate update failed: case=%s sighting=%s', case.pk, s.pk)
    return created


# ---------------------------------------------------------------- 긴 트랙 재전송 (upsert)

# 품질이 더 좋은 베스트샷이 오면 통째로 바꾸는 필드
BEST_SHOT_FIELDS = ('t_best', 'frame_idx', 'frame_w', 'frame_h', 'bbox', 'attributes', 'description_ko',
                    'sentence_en', 'yolo_items', 'quality')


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
