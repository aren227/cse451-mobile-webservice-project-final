from datetime import timedelta

from django.test import SimpleTestCase

from search import scoring, services
from search.models import SearchCase, Sighting
from search.vocab import field_values, merge_values
from .helpers import QUERY_ATTRS, T0, TARGET_ATTRS, SearchTestCase, cleanup_media, make_camera, make_sighting


def tearDownModule():
    cleanup_media()


class AttrScoreTest(SimpleTestCase):
    def test_score_is_ratio_of_exact_matches(self):
        # 지정한 항목 중 똑같은 항목의 비율 (가중치·부분 점수 없음, unknown은 안 맞음)
        q = {'top_color': 'blue', 'bottom_color': 'black', 'gender': 'male', 'carry': 'cane', 'hat': None}
        s = {'top_color': 'gray', 'bottom_color': 'black', 'gender': 'unknown', 'carry': 'umbrella'}
        score, matched = scoring.attr_score(q, s)
        self.assertEqual(matched, {'top_color': 'mismatch', 'bottom_color': 'match',
                                   'gender': 'unknown', 'carry': 'mismatch'})
        self.assertEqual(score, 1 / 4)

    def test_no_partial_scores(self):
        self.assertEqual(scoring.attr_sim('top_type', 'padding', 'jacket'), (0.0, 'mismatch'))
        self.assertEqual(scoring.attr_sim('top_color', 'gray', 'white'), (0.0, 'mismatch'))
        self.assertEqual(scoring.attr_sim('top_color', 'gray', 'unknown'), (0.0, 'unknown'))

    def test_navy_and_brown_are_merged_into_black(self):
        # VLM이 거의 구분하지 못하는 남색·갈색은 어휘에서 빠지고 검정으로 봄 (옛 에지·앱 호환)
        self.assertNotIn('navy', field_values('top_color'))
        self.assertNotIn('brown', field_values('bottom_color'))
        self.assertEqual(merge_values({'top_color': 'navy', 'bottom_color': 'brown', 'gender': 'male'}),
                         {'top_color': 'black', 'bottom_color': 'black', 'gender': 'male'})

    def test_jeans_are_merged_into_pants(self):
        # VLM이 청바지를 33%만 청바지로 읽음 → 어휘에서 빼고 긴바지로 (청바지는 하의 색 파랑으로 구분)
        self.assertNotIn('jeans', field_values('bottom_type'))
        self.assertEqual(merge_values({'bottom_type': 'jeans', 'bottom_color': 'blue'}),
                         {'bottom_type': 'pants', 'bottom_color': 'blue'})
        # 다른 필드의 같은 글자는 그대로 (합치는 규칙은 필드별)
        self.assertEqual(merge_values({'top_type': 'jeans'}), {'top_type': 'jeans'})

    def test_no_specified_fields(self):
        self.assertEqual(scoring.attr_score({'gender': None}, {'gender': 'male'}), (None, {}))

    def test_search_score_is_attribute_score(self):
        # 검색 점수 S = 인상착의 점수 그대로 (사진 임베딩 없음). 지정한 속성이 없으면 0
        self.assertEqual(scoring.score(QUERY_ATTRS, TARGET_ATTRS), scoring.attr_score(QUERY_ATTRS, TARGET_ATTRS))
        self.assertEqual(scoring.score(QUERY_ATTRS, TARGET_ATTRS)[0], 1.0)
        self.assertEqual(scoring.score({'gender': None}, TARGET_ATTRS), (0.0, {}))


class SamePersonTest(SimpleTestCase):
    """같은 사람 규칙 (조정값 없음): 묶음의 모든 기록과 인상착의 9개가 모두 같고 · 이동 가능"""

    def group(self, attrs, xy=None, t=None):
        """기록마다 다른 카메라(같은 카메라 규칙이 안 걸리게), 트랙은 t초 한 순간"""
        n = len(attrs)
        xy, t = xy or [(0, 0)] * n, t or [0] * n
        where = [(f'c{i}', xy[i][0], xy[i][1], t[i], t[i]) for i in range(n)]
        return scoring.group_greedy(where, attrs)

    def test_same_attributes_merged_different_not(self):
        other = {**TARGET_ATTRS, 'top_color': 'beige'}
        self.assertEqual(self.group([TARGET_ATTRS, TARGET_ATTRS, other, TARGET_ATTRS]), [[0, 1, 3], [2]])

    def test_only_cane_differs_is_another_person(self):
        # S1의 P01(지팡이)과 P03(같은 옷, 지팡이 없음): 항목 하나만 달라도 다른 사람
        no_cane = {**TARGET_ATTRS, 'carry': 'none'}
        self.assertEqual(self.group([TARGET_ATTRS, no_cane, TARGET_ATTRS]), [[0, 2], [1]])

    def test_unknown_is_compared_as_a_value(self):
        # 한쪽만 unknown이면 다름, 둘 다 unknown이면 같음
        hat_unknown = {**TARGET_ATTRS, 'hat': 'unknown'}
        self.assertEqual(self.group([TARGET_ATTRS, hat_unknown, hat_unknown]), [[0], [1, 2]])

    def test_same_clothes_split_by_movement(self):
        # 옷차림이 같은 두 사람: A는 0m 근처, B는 500m 떨어진 곳에서 번갈아 찍힘 (인상착의만 보면 넷 다 한 사람)
        # A2(30초)는 B(10초, 480m)와 이동 불가 → A 묶음, B2(40초)는 A와 이동 불가 → B 묶음
        groups = self.group([TARGET_ATTRS] * 4, xy=[(0, 0), (500, 0), (20, 0), (510, 0)], t=[0, 10, 30, 40])
        self.assertEqual(groups, [[0, 2], [1, 3]])

    def test_must_be_reachable_from_every_member(self):
        # 묶기는 시간순이 아니라 S순: A(0m, 0초)·B(30m, 20초) 다음에 C(30m, 10초)가 옴
        # C는 B와는 이동 가능하지만 A에서 10초에 30m는 불가능(1.5 m/s면 15m) → 따로
        groups = self.group([TARGET_ATTRS] * 3, xy=[(0, 0), (30, 0), (30, 0)], t=[0, 20, 10])
        self.assertEqual(groups, [[0, 1], [2]])

    def test_feasible_speed_limit(self):
        # V_MAX 1.5 m/s: 트랙 사이 빈 시간 100초면 150m까지
        self.assertTrue(scoring.feasible(('a', 0, 0, 0, 0), ('b', 150, 0, 100, 100)))
        self.assertFalse(scoring.feasible(('a', 0, 0, 0, 0), ('b', 160, 0, 100, 100)))
        # 빈 시간은 앞 트랙 끝 ~ 다음 트랙 시작: 0~90초 트랙 뒤 100초에 100m면 10초에 100m → 불가능
        self.assertFalse(scoring.feasible(('a', 0, 0, 0, 90), ('b', 100, 0, 100, 120)))
        # 시간이 겹치면 빈 시간 0 → 같은 위치 카메라만
        self.assertTrue(scoring.feasible(('a', 0, 0, 0, 10), ('b', 0, 0, 5, 20)))
        self.assertFalse(scoring.feasible(('a', 0, 0, 0, 10), ('b', 10, 0, 5, 20)))

    def test_same_camera_overlapping_tracks_are_two_people(self):
        # 같은 카메라에 동시에 보인 두 트랙 = 두 사람. 시간이 안 겹치면(다시 들어옴) 같은 사람일 수 있음
        self.assertFalse(scoring.feasible(('cam01', 0, 0, 0, 10), ('cam01', 0, 0, 5, 15)))
        self.assertTrue(scoring.feasible(('cam01', 0, 0, 0, 10), ('cam01', 0, 0, 12, 20)))


class RankingApiTest(SearchTestCase):
    """심어 둔 타깃 묶음이 수색을 만든 자리에서 1위가 되는지"""

    def setUp(self):
        super().setUp()
        self.cams = c = {
            'cam01': make_camera('cam01', 0, 0), 'cam02': make_camera('cam02', 100, 0),
            'cam03': make_camera('cam03', 100, 150), 'cam04': make_camera('cam04', -80, 40),
            'camFar': make_camera('camFar', 1000, 0),
        }
        # 타깃: 3대 카메라를 시간순으로 지나감 (이동 가능)
        self.target_ids = [
            make_sighting(c['cam01'], T0 + timedelta(seconds=60), TARGET_ATTRS).id,
            make_sighting(c['cam02'], T0 + timedelta(seconds=240), TARGET_ATTRS).id,
            make_sighting(c['cam03'], T0 + timedelta(seconds=480), TARGET_ATTRS).id,
        ]
        # 같은 옷이지만 지팡이가 없는 사람 → 다른 사람, 점수는 지정한 7개 중 6개 = 0.857
        self.lookalike_ids = [
            make_sighting(c['cam04'], T0 + timedelta(seconds=100), {**TARGET_ATTRS, 'carry': 'none'}).id,
            make_sighting(c['cam01'], T0 + timedelta(seconds=300), {**TARGET_ATTRS, 'carry': 'none'}).id,
        ]
        # 나머지 행인 (속성이 거의 안 맞음 → 최소 점수 미만)
        self.walker_ids = []
        for i in range(12):
            attrs = {'gender': 'female', 'age_group': 'young', 'top_type': 'hoodie',
                     'top_color': ['red', 'blue', 'white'][i % 3], 'bottom_type': 'shorts', 'bottom_color': 'blue'}
            cam = list(c.values())[i % 4]
            self.walker_ids.append(make_sighting(cam, T0 + timedelta(seconds=30 * i + 5), attrs).id)
        # 실종 시각보다 한참 전 기록 (시간 필터로 제외)
        self.too_early = make_sighting(c['cam01'], T0 - timedelta(hours=2), TARGET_ATTRS).id

    def route_ids(self, case_id):
        """후보별 동선 기록 id 목록"""
        cands = self.searcher_c.get(f'/api/cases/{case_id}/').json()['candidates']
        return [[p['sighting']['id'] for p in self.searcher_c.get(f"/api/candidates/{c['id']}/route/").json()['points']]
                for c in cands]

    def test_planted_target_ranks_first(self):
        # 만든 응답에 바로 후보 목록 (기다리는 단계 없음)
        cands = self.create_case()['candidates']
        self.assertEqual(cands, self.searcher_c.get(f"/api/cases/{cands[0]['case_id']}/").json()['candidates'])
        self.assertEqual([c['rank'] for c in cands], list(range(1, len(cands) + 1)))
        top = cands[0]
        self.assertEqual((top['score'], top['num_sightings']), (1.0, 3))
        route = self.searcher_c.get(f"/api/candidates/{top['id']}/route/").json()
        self.assertEqual([p['sighting']['id'] for p in route['points']], self.target_ids)
        self.assertEqual([p['camera_id'] for p in route['points']], ['cam01', 'cam02', 'cam03'])
        self.assertEqual(top['last_sighting']['id'], self.target_ids[-1])
        self.assertEqual(top['matched_attrs']['top_color'], 'match')
        self.assertNotIn('hat', top['matched_attrs'])  # 검색어에 지정 안 한 필드는 빠짐
        # 지팡이 없는 사람은 2위 한 명 (지정한 7개 중 6개)
        self.assertEqual(sum(v is not None for v in QUERY_ATTRS.values()), 7)
        self.assertEqual(cands[1]['score'], round(6 / 7, 4))
        self.assertEqual(sorted(self.route_ids(top['case_id'])[1]), self.lookalike_ids)
        # 후보끼리 기록이 겹치지 않고, 시간 필터에 걸린 기록과 속성이 거의 안 맞는 행인은 없음
        all_ids = sum(self.route_ids(top['case_id']), [])
        self.assertEqual(len(all_ids), len(set(all_ids)))
        self.assertNotIn(self.too_early, all_ids)
        self.assertFalse(set(all_ids) & set(self.walker_ids))
        scores = [cnd['score'] for cnd in cands]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_no_similar_candidates_gives_empty_list(self):
        # 데이터에 없는 인상착의 → 최고 S가 MIN_SCORE를 넘는 묶음이 없음 = "유사 후보 없음" (리뷰 B6)
        attrs = {'gender': 'female', 'age_group': 'child', 'top_type': 'coat', 'top_color': 'yellow',
                 'bottom_type': 'skirt', 'bottom_color': 'pink'}
        self.assertEqual(self.create_case(query_attrs=attrs)['candidates'], [])

    def test_impossible_pair_is_not_merged(self):
        # 인상착의는 같지만 1000m 떨어진 카메라에 20초 차이 → 같은 사람일 수 없음
        far = make_sighting(self.cams['camFar'], T0 + timedelta(seconds=80), TARGET_ATTRS)
        routes = self.route_ids(self.create_case()['id'])
        for ids in routes:
            self.assertFalse(far.id in ids and self.target_ids[0] in ids)
        # 위치 조건이 없어 먼 카메라 기록도 후보 범위 안 (따로 후보가 됨)
        self.assertIn(far.id, sum(routes, []))

    def test_time_condition_excludes_old_sightings(self):
        # 후보 범위 = 시간 조건만: 실종 시각 − 30분보다 이른 기록은 빠지고, 실종 시각이 없으면 다 들어옴
        self.assertNotIn(self.too_early, sum(self.route_ids(self.create_case()['id']), []))
        self.assertIn(self.too_early, sum(self.route_ids(self.create_case(missing_time=None)['id']), []))

    def test_new_sighting_joins_target_candidate(self):
        # 수색을 만든 뒤 들어온 기록은 다시 랭킹하지 않고 같은 사람 후보에 이어 붙음 = 알림 (live 연결)
        case = self.create_case()
        top = case['candidates'][0]
        new = make_sighting(self.cams['cam02'], T0 + timedelta(seconds=700), TARGET_ATTRS)
        links = services.on_new_sighting(new)
        self.assertEqual([(x.candidate_id, x.live) for x in links], [(top['id'], True)])
        top = self.searcher_c.get(f"/api/cases/{case['id']}/").json()['candidates'][0]
        self.assertEqual((top['num_sightings'], top['last_sighting']['id']), (4, new.id))
        # 점수가 같으면 최근 기록이 대표 사진
        self.assertEqual(top['rep_sighting']['id'], new.id)
        # 같은 기록이 다시 들어와도(긴 트랙 재전송) 알림은 한 번만
        self.assertEqual(services.on_new_sighting(new), [])


class ScoreTest(SearchTestCase):
    """S는 그 기록의 인상착의만으로 정해지는 절대값 → 후보·알림 기준(MIN_SCORE 0.7) 하나로 판단"""

    def setUp(self):
        super().setUp()
        self.cam = make_camera('cam01', 0, 0)
        self.far = make_camera('camFar', 1000, 0)

    def test_score_is_absolute(self):
        ok = make_sighting(self.cam, T0 + timedelta(seconds=60), TARGET_ATTRS)
        partial = make_sighting(self.cam, T0 + timedelta(seconds=120), {**TARGET_ATTRS, 'top_color': 'red',
                                                                        'bottom_color': 'blue', 'carry': 'none'})
        case = self.create_case()
        self.assertEqual([(c['rep_sighting']['id'], c['score']) for c in case['candidates']], [(ok.id, 1.0)])
        # 상의·하의 색·지팡이가 다름 → S < 0.7 → 후보 아님. 기록이 더 들어와도 각 기록의 S는 그대로
        obj = SearchCase.objects.get(pk=case['id'])
        before = [services.score_one(obj, s)[0] for s in (ok, partial)]
        make_sighting(self.cam, T0 + timedelta(seconds=180), TARGET_ATTRS)
        self.assertEqual([services.score_one(obj, s)[0] for s in (ok, partial)], before)
        self.assertLess(before[1], 0.7)

    def test_ties_rank_most_recent_first(self):
        # 인상착의가 같아 점수가 같은 두 사람(1000m 떨어져 같은 사람일 수 없음) → 최근 목격이 위
        a = make_sighting(self.cam, T0 + timedelta(seconds=60), TARGET_ATTRS)
        b = make_sighting(self.far, T0 + timedelta(seconds=120), TARGET_ATTRS)
        case = self.create_case()
        self.assertEqual([c['rep_sighting']['id'] for c in case['candidates']], [b.id, a.id])
        # a 쪽에 더 최근 기록이 붙으면 그 후보가 위로
        c = make_sighting(self.cam, T0 + timedelta(seconds=130), TARGET_ATTRS)
        services.on_new_sighting(c)
        cands = self.searcher_c.get(f"/api/cases/{case['id']}/").json()['candidates']
        self.assertEqual([(x['rep_sighting']['id'], x['num_sightings'], x['rank']) for x in cands],
                         [(c.id, 2, 1), (b.id, 1, 2)])

    def test_query_needs_an_attribute(self):
        # 점수가 인상착의뿐이라 하나도 지정하지 않은 수색은 만들 수 없음
        r = self.searcher_c.post('/api/cases/', {'query_attrs': {'gender': None}}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('query_attrs', r.json())
        self.assertFalse(SearchCase.objects.exists())
        self.assertEqual(Sighting.objects.count(), 0)
