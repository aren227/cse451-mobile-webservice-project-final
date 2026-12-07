from datetime import timedelta

import numpy as np
from django.test import SimpleTestCase

from search import scoring, services
from search.embeddings import from_bytes
from search.models import SearchCase, Sighting
from .helpers import DIM, T0, TARGET_ATTRS, SearchTestCase, Vec, cleanup_media, make_camera, make_sighting


def tearDownModule():
    cleanup_media()


class AttrScoreTest(SimpleTestCase):
    def test_exact_partial_unknown_mismatch(self):
        q = {'top_color': 'navy', 'bottom_color': 'black', 'gender': 'male', 'carry': 'cane', 'hat': None}
        s = {'top_color': 'blue', 'bottom_color': 'black', 'gender': 'unknown', 'carry': 'umbrella'}
        score, matched = scoring.attr_score(q, s)
        self.assertEqual(matched, {'top_color': 'partial', 'bottom_color': 'match',
                                   'gender': 'unknown', 'carry': 'mismatch'})
        # 가중 평균: top_color 0.6(부분) · bottom_color 1 · gender 0.3(unknown) · carry 0
        w = scoring.attr_weights()
        expected = (w['top_color'] * 0.6 + w['bottom_color'] * 1 + w['gender'] * 0.3 + w['carry'] * 0) / \
                   (w['top_color'] + w['bottom_color'] + w['gender'] + w['carry'])
        self.assertAlmostEqual(score, expected, places=6)

    def test_similarity_is_symmetric(self):
        self.assertEqual(scoring.attr_sim('top_color', 'blue', 'navy'), scoring.attr_sim('top_color', 'navy', 'blue'))
        self.assertEqual(scoring.attr_sim('top_type', 'padding', 'jacket')[0], 0.5)

    def test_no_specified_fields(self):
        self.assertEqual(scoring.attr_score({'gender': None}, {'gender': 'male'}), (None, {}))

    def test_fixed_range_image_score_and_combine(self):
        # 외형 점수: 고정 구간 [COS_LO 0.15, COS_HI 0.35] → 0~1 (밖은 자름). 수색 안 다른 기록과 상관없는 절대값
        self.assertEqual([round(scoring.img_score(c), 6) for c in (0.05, 0.15, 0.25, 0.35, 0.9)],
                         [0.0, 0.0, 0.5, 1.0, 1.0])
        self.assertAlmostEqual(scoring.combine(1.0, 0.5), 0.55 + 0.45 * 0.5)
        # 검색어에 지정한 속성이 하나도 없으면 S = 외형 점수
        self.assertEqual(scoring.combine(None, 0.5), 0.5)


class SamePersonTest(SimpleTestCase):
    """같은 사람 규칙 (동선 묶기): 묶음 평균 외형과 코사인 >= 0.85, 모든 기록과 속성 일치도 >= 0.95 · 이동 가능"""

    def setUp(self):
        self.v = Vec(1)

    def group(self, e, xy=None, t=None, attrs=None):
        """기록마다 다른 카메라(같은 카메라 규칙이 안 걸리게), 트랙은 t초 한 순간"""
        n = len(e)
        xy, t = xy or [(0, 0)] * n, t or [0] * n
        where = [(f'c{i}', xy[i][0], xy[i][1], t[i], t[i]) for i in range(n)]
        return scoring.group_greedy(np.stack(e), where, attrs or [TARGET_ATTRS] * n)

    def test_similar_appearance_merged_different_not(self):
        a, b = self.v.rand(), self.v.rand()
        self.assertEqual(self.group([self.v.near(a), self.v.near(a), self.v.near(b), self.v.near(a)]),
                         [[0, 1, 3], [2]])

    def test_hard_negative_with_same_clothes_split_by_movement(self):
        # 옷차림·외형이 같은 두 사람: A는 0m 근처, B는 500m 떨어진 곳에서 번갈아 찍힘 (외형만 보면 넷 다 한 사람)
        # A2(30초)는 B(10초, 480m)와 이동 불가 → A 묶음, B2(40초)는 A와 이동 불가 → B 묶음
        a = self.v.rand()
        groups = self.group([self.v.near(a) for _ in range(4)],
                            xy=[(0, 0), (500, 0), (20, 0), (510, 0)], t=[0, 10, 30, 40])
        self.assertEqual(groups, [[0, 2], [1, 3]])

    def test_same_appearance_different_attributes_split(self):
        # 사진은 거의 같아도(같은 옷의 다른 사람) VLM 속성이 다르면 따로: 상의 색이 다른 기록은 일치도 < 0.95
        a = self.v.rand()
        other = {**TARGET_ATTRS, 'top_color': 'brown', 'age_group': 'adult'}
        self.assertLess(scoring.attr_agree(TARGET_ATTRS, other), 0.95)
        self.assertEqual(self.group([self.v.near(a) for _ in range(3)], attrs=[TARGET_ATTRS, other, TARGET_ATTRS]),
                         [[0, 2], [1]])
        # 속성이 전부 unknown인 기록은 비교할 근거가 없어 묶이지 않음
        self.assertEqual(scoring.attr_agree({f: 'unknown' for f in TARGET_ATTRS}, TARGET_ATTRS), 0.0)

    def test_group_mean_rule_and_order(self):
        # 한 장끼리는 코사인 0.97·0.87 ≈ 0.84 < 0.85지만, 같은 사람 2장의 평균 외형과는 약 0.86 → 묶음에 들어감
        e = np.eye(DIM)
        g1 = 0.97 * e[0] + np.sqrt(1 - 0.97 ** 2) * e[1]
        g2 = 0.97 * e[0] + np.sqrt(1 - 0.97 ** 2) * e[2]
        h = 0.87 * e[0] + np.sqrt(1 - 0.87 ** 2) * e[3]
        self.assertEqual(self.group([g1, g2, h]), [[0, 1, 2]])
        # 입력 순서(S 높은 순)대로 처리: h가 먼저면 g1과 한 장끼리 비교라 따로 남음
        self.assertEqual(self.group([h, g1, g2]), [[0], [1, 2]])

    def test_incomparable_embedding_stays_alone(self):
        # 모델·차원이 다른 기록은 0벡터 → 어느 묶음에도 안 들어감
        a = self.v.rand()
        self.assertEqual(self.group([self.v.near(a), np.zeros(DIM), self.v.near(a)]), [[0, 2], [1]])

    def test_only_cane_differs_is_another_person(self):
        # S1의 P01(지팡이)과 P03(같은 옷, 지팡이 없음): 일치도 1 − 0.07 = 0.93 < 0.95 → 따로 (0.9였을 때는 섞였음)
        a = self.v.rand()
        no_cane = {**TARGET_ATTRS, 'carry': 'none'}
        self.assertAlmostEqual(scoring.attr_agree({**TARGET_ATTRS, 'carry': 'cane'}, no_cane), 0.93, places=2)
        self.assertEqual(self.group([self.v.near(a) for _ in range(3)],
                                    attrs=[{**TARGET_ATTRS, 'carry': 'cane'}, no_cane, {**TARGET_ATTRS, 'carry': 'cane'}]),
                         [[0, 2], [1]])

    def test_feasible_speed_limit(self):
        # V_MAX 1.5 × 1.3 = 1.95 m/s, 여유 15m: 트랙 사이 빈 시간 100초면 210m까지
        self.assertTrue(scoring.feasible(('a', 0, 0, 0, 0), ('b', 200, 0, 100, 100)))
        self.assertFalse(scoring.feasible(('a', 0, 0, 0, 0), ('b', 250, 0, 100, 100)))
        # 빈 시간은 앞 트랙 끝 ~ 다음 트랙 시작: 0~90초 트랙 뒤 100초에 200m면 10초에 200m → 불가능
        self.assertFalse(scoring.feasible(('a', 0, 0, 0, 90), ('b', 200, 0, 100, 120)))
        # 시간이 겹치면 빈 시간 0 → 여유 15m 안의 카메라만
        self.assertTrue(scoring.feasible(('a', 0, 0, 0, 10), ('b', 10, 0, 5, 20)))
        self.assertFalse(scoring.feasible(('a', 0, 0, 0, 10), ('b', 40, 0, 5, 20)))

    def test_same_camera_overlapping_tracks_are_two_people(self):
        # 같은 카메라에 동시에 보인 두 트랙 = 두 사람. 시간이 안 겹치면(다시 들어옴) 같은 사람일 수 있음
        self.assertFalse(scoring.feasible(('cam01', 0, 0, 0, 10), ('cam01', 0, 0, 5, 15)))
        self.assertTrue(scoring.feasible(('cam01', 0, 0, 0, 10), ('cam01', 0, 0, 12, 20)))


class RankingApiTest(SearchTestCase):
    """가짜 임베딩으로 심어 둔 타깃 묶음이 1위가 되는지"""

    def setUp(self):
        super().setUp()
        v = self.v = Vec(42)
        self.cams = {
            'cam01': make_camera('cam01', 0, 0), 'cam02': make_camera('cam02', 100, 0),
            'cam03': make_camera('cam03', 100, 150), 'cam04': make_camera('cam04', -80, 40),
            'camFar': make_camera('camFar', 1000, 0),
        }
        self.target = v.rand()
        self.q = v.near(self.target, sigma=1.0)  # 검색어 텍스트 임베딩 (타깃 외형과 어느 정도 닮음)
        c = self.cams
        # 타깃: 3대 카메라를 시간순으로 지나감 (이동 가능)
        self.target_ids = [
            make_sighting(c['cam01'], T0 + timedelta(seconds=60), TARGET_ATTRS, v.near(self.target)).id,
            make_sighting(c['cam02'], T0 + timedelta(seconds=240), TARGET_ATTRS, v.near(self.target)).id,
            make_sighting(c['cam03'], T0 + timedelta(seconds=480), TARGET_ATTRS, v.near(self.target)).id,
        ]
        # 속성은 똑같지만 외형이 다른 사람
        other = v.rand()
        self.lookalike_ids = [
            make_sighting(c['cam04'], T0 + timedelta(seconds=100), TARGET_ATTRS, v.near(other)).id,
            make_sighting(c['cam01'], T0 + timedelta(seconds=300), TARGET_ATTRS, v.near(other)).id,
        ]
        # 나머지 행인 (속성이 거의 안 맞음 → 최소 점수 미만)
        self.walker_ids = []
        for i in range(12):
            attrs = {'gender': 'female', 'age_group': 'young', 'top_type': 'hoodie',
                     'top_color': ['red', 'blue', 'white'][i % 3], 'bottom_type': 'jeans', 'bottom_color': 'blue'}
            cam = list(c.values())[i % 4]
            self.walker_ids.append(make_sighting(cam, T0 + timedelta(seconds=30 * i), attrs, v.rand()).id)
        # 실종 시각보다 한참 전 기록 (시간 필터로 제외)
        self.too_early = make_sighting(c['cam01'], T0 - timedelta(hours=2), TARGET_ATTRS, v.near(self.target)).id

    def test_planted_target_ranks_first(self):
        case = self.create_case()
        self.assertEqual((case['emb_status'], case['candidates']), ('pending', []))
        self.assertEqual(case['query_text_en'],
                         'a photo of an elderly man wearing a gray padded jacket and black pants, carrying a cane.')

        r = self.post_embedding(case['id'], self.q)
        self.assertEqual(r['emb_status'], 'ready')

        body = self.searcher_c.get(f"/api/cases/{case['id']}/").json()
        cands = body['candidates']
        self.assertEqual(r['num_candidates'], len(cands))
        self.assertEqual([c['rank'] for c in cands], list(range(1, len(cands) + 1)))
        top = cands[0]
        self.assertEqual(top['num_sightings'], 3)
        # 속성이 똑같은 닮은 사람은 외형이 달라 타깃 동선에 섞이지 않음
        route = self.searcher_c.get(f"/api/candidates/{top['id']}/route/").json()
        self.assertEqual([p['sighting']['id'] for p in route['points']], self.target_ids)
        self.assertEqual([p['camera_id'] for p in route['points']], ['cam01', 'cam02', 'cam03'])
        self.assertEqual(top['last_sighting']['id'], self.target_ids[-1])
        self.assertEqual(top['matched_attrs']['top_color'], 'match')
        self.assertNotIn('hat', top['matched_attrs'])  # 검색어에 지정 안 한 필드는 빠짐
        self.assertGreater(top['emb_score'], 0)
        # 후보끼리 기록이 겹치지 않고, 시간 필터에 걸린 기록은 없음
        all_ids = []
        for cnd in cands:
            pts = self.searcher_c.get(f"/api/candidates/{cnd['id']}/route/").json()['points']
            all_ids += [p['sighting']['id'] for p in pts]
        self.assertEqual(len(all_ids), len(set(all_ids)))
        self.assertNotIn(self.too_early, all_ids)
        # 속성이 거의 안 맞는 행인은 최소 점수 미만이라 후보에 없음 (예전에는 항상 5명을 채웠음)
        self.assertFalse(set(all_ids) & set(self.walker_ids))
        # 점수는 내림차순
        scores = [cnd['score'] for cnd in cands]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_no_similar_candidates_gives_empty_list(self):
        # 데이터에 없는 인상착의 → 최고 S가 MIN_SCORE를 넘는 묶음이 없음 = "유사 후보 없음" (리뷰 B6)
        attrs = {'gender': 'female', 'age_group': 'child', 'top_type': 'coat', 'top_color': 'yellow',
                 'bottom_type': 'skirt', 'bottom_color': 'pink'}
        case = self.create_case(query_attrs=attrs)
        self.assertEqual(self.post_embedding(case['id'], self.v.rand())['num_candidates'], 0)
        body = self.searcher_c.get(f"/api/cases/{case['id']}/").json()
        self.assertEqual((body['emb_status'], body['candidates']), ('ready', []))

    def route_ids(self, case_id):
        """후보별 동선 기록 id 목록"""
        cands = self.searcher_c.get(f'/api/cases/{case_id}/').json()['candidates']
        return [[p['sighting']['id'] for p in self.searcher_c.get(f"/api/candidates/{c['id']}/route/").json()['points']]
                for c in cands]

    def test_impossible_pair_is_not_merged(self):
        # 같은 외형이지만 1000m 떨어진 카메라에 20초 차이 → 같은 사람일 수 없음
        far = make_sighting(self.cams['camFar'], T0 + timedelta(seconds=80), TARGET_ATTRS, self.v.near(self.target))
        case = self.create_case()
        self.post_embedding(case['id'], self.q)
        routes = self.route_ids(case['id'])
        for ids in routes:
            self.assertFalse(far.id in ids and self.target_ids[0] in ids)
        # 위치 조건이 없어 먼 카메라 기록도 후보 범위 안 (따로 후보가 됨)
        self.assertIn(far.id, sum(routes, []))

    def test_time_condition_excludes_old_sightings(self):
        # 후보 범위 = 시간 조건만: 실종 시각 − 30분보다 이른 기록은 빠지고, 실종 시각이 없으면 다 들어옴
        case = self.create_case()
        self.post_embedding(case['id'], self.q)
        self.assertNotIn(self.too_early, sum(self.route_ids(case['id']), []))
        case = self.create_case(missing_time=None)
        self.post_embedding(case['id'], self.q)
        self.assertIn(self.too_early, sum(self.route_ids(case['id']), []))

    def test_different_emb_model_gets_zero_embedding_score(self):
        # 모델이 다른 검색어 임베딩 → 모든 기록의 외형 점수 0 → 속성이 다 맞아도 S = 0.55 < MIN_SCORE 0.7 → 후보 없음
        case = self.create_case()
        self.post_embedding(case['id'], self.q, model='other-model')
        obj = SearchCase.objects.get(pk=case['id'])
        s = Sighting.objects.get(pk=self.target_ids[0])
        self.assertEqual(services.score_one(obj, s, from_bytes(obj.query_emb))[2], 0.0)
        self.assertEqual(self.searcher_c.get(f"/api/cases/{case['id']}/").json()['candidates'], [])

    def test_new_sighting_joins_target_candidate(self):
        # 수색을 만든 뒤 들어온 기록은 다시 랭킹하지 않고 같은 사람 후보에 이어 붙음 = 알림 (live 연결)
        case = self.create_case()
        self.post_embedding(case['id'], self.q)
        top = self.searcher_c.get(f"/api/cases/{case['id']}/").json()['candidates'][0]
        new = make_sighting(self.cams['cam02'], T0 + timedelta(seconds=700), TARGET_ATTRS, self.v.near(self.target))
        links = services.on_new_sighting(new)
        self.assertEqual([(x.candidate_id, x.live) for x in links], [(top['id'], True)])
        top = self.searcher_c.get(f"/api/cases/{case['id']}/").json()['candidates'][0]
        self.assertEqual((top['num_sightings'], top['last_sighting']['id']), (4, new.id))
        # 같은 기록이 다시 들어와도(긴 트랙 재전송) 알림은 한 번만
        self.assertEqual(services.on_new_sighting(new), [])


class FixedScoreTest(SearchTestCase):
    """S는 고정 구간 외형 점수를 쓰는 절대값 → 후보·알림 기준(MIN_SCORE 0.7) 하나로 판단, 넘는 묶음이 없으면 '유사 후보 없음'"""

    def setUp(self):
        super().setUp()
        self.v = Vec(3)
        self.cam = make_camera('cam01', 0, 0)
        self.q = self.v.rand()

    def add(self, attrs, cos, sec):
        return make_sighting(self.cam, T0 + timedelta(seconds=sec), attrs, self.v.at_cos(self.q, cos))

    def test_score_is_absolute(self):
        ok = self.add(TARGET_ATTRS, 0.30, 60)
        weak = self.add(TARGET_ATTRS, 0.05, 120)
        case = self.create_case()
        self.post_embedding(case['id'], self.q)
        cands = self.searcher_c.get(f"/api/cases/{case['id']}/").json()['candidates']
        # 검색어와 안 닮은 외형(코사인 0.05) → 외형 점수 0, S = 0.55 < 0.7 → 속성이 다 맞아도 후보 아님
        self.assertEqual([c['rep_sighting']['id'] for c in cands], [ok.id])
        # 외형 점수 = (0.30 − 0.15) / 0.2 = 0.75, S = 0.55·1.0 + 0.45·0.75
        self.assertEqual([cands[0][k] for k in ('attr_score', 'emb_score', 'score')], [1.0, 0.75, 0.8875])
        # 기록이 더 들어와도 각 기록의 S는 그대로 (예전 min-max는 수색 안 다른 기록에 따라 바뀜)
        obj = SearchCase.objects.get(pk=case['id'])
        self.add(TARGET_ATTRS, 0.34, 180)
        q = from_bytes(obj.query_emb)
        self.assertEqual([round(services.score_one(obj, s, q)[0], 4) for s in (ok, weak)], [0.8875, 0.55])

    def test_below_min_score_is_no_match(self):
        # 속성 일부만 맞음(0.47: 상의·하의 색이 다름) + 외형도 안 닮음 → S = 0.55·0.47 ≈ 0.26 < 0.7 → "유사 후보 없음"
        partial = {**TARGET_ATTRS, 'top_color': 'red', 'bottom_color': 'blue', 'carry': 'none'}
        self.add(partial, 0.05, 60)
        case = self.create_case()
        self.post_embedding(case['id'], self.q)
        body = self.searcher_c.get(f"/api/cases/{case['id']}/").json()
        self.assertEqual((body['emb_status'], body['candidates']), ('ready', []))
