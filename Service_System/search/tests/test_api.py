from datetime import timedelta
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from search.embeddings import encode_b64
from search.models import Camera, CaseAlert, MapInfo, SearchCase, Sighting
from search.serializers import iso

from .helpers import (DIM, MODEL, T0, TARGET_ATTRS, SearchTestCase, Vec, cleanup_media, jpeg_bytes,
                      make_camera, make_sighting, make_user, client_for, upload_payload)

SIGHTING_KEYS = {'id', 'camera', 'edge_id', 'track_id', 't_start', 't_end', 't_best', 'frame_idx', 'bbox',
                 'attributes', 'description_ko', 'sentence_en', 'yolo_items', 'quality', 'image_url',
                 'frame_image_url', 'created_at'}
CASE_KEYS = {'id', 'title', 'status', 'emb_status', 'query_attrs', 'query_text_en', 'missing_time',
             'created_at', 'closed_at'}
CANDIDATE_KEYS = {'id', 'case_id', 'rank', 'score', 'attr_score', 'emb_score', 'matched_attrs',
                  'num_sightings', 'rep_sighting', 'last_sighting', 'confirmed'}
ISO_MS = r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}\+09:00$'


def tearDownModule():
    cleanup_media()


class PermissionTest(SearchTestCase):
    def setUp(self):
        super().setUp()
        make_camera('cam01', 0, 0)

    def test_me_reports_role(self):
        for client, role in ((self.admin_c, 'admin'), (self.device_c, 'device'), (self.searcher_c, 'searcher')):
            r = client.get('/api/me/')
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()['role'], role)
        self.assertEqual(self.anon_c.get('/api/me/').status_code, 401)
        nobody = make_user('nobody')
        self.assertIsNone(client_for(nobody).get('/api/me/').json()['role'])

    def test_device_cannot_use_searcher_endpoints(self):
        for path in ('/api/cases/', '/api/sightings/', '/api/alerts/'):
            with self.subTest(path=path):
                self.assertEqual(self.device_c.get(path).status_code, 403)
        r = self.device_c.post('/api/cases/', {'query_attrs': {}}, format='json')
        self.assertEqual(r.status_code, 403)

    def test_searcher_cannot_upload_or_take_jobs(self):
        r = self.searcher_c.post('/api/sightings/', upload_payload(), format='multipart')
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Sighting.objects.exists())
        self.assertEqual(self.searcher_c.get('/api/search-jobs/').status_code, 403)

    def test_anonymous_is_401(self):
        self.assertEqual(self.anon_c.get('/api/cases/').status_code, 401)
        self.assertEqual(self.anon_c.post('/api/sightings/', upload_payload(), format='multipart').status_code, 401)
        self.assertEqual(self.anon_c.get('/api/cameras/').status_code, 401)

    def test_admin_can_do_everything(self):
        self.assertEqual(self.admin_c.post('/api/sightings/', upload_payload(), format='multipart').status_code, 201)
        self.assertEqual(self.admin_c.get('/api/sightings/').status_code, 200)
        self.assertEqual(self.admin_c.get('/api/search-jobs/').status_code, 200)

    def test_only_admin_can_bulk_register(self):
        data = {'cameras': [{'id': 'cam09', 'name': 'x', 'x': 1, 'y': 2}]}
        self.assertEqual(self.searcher_c.post('/api/cameras/bulk/', data, format='json').status_code, 403)
        self.assertEqual(self.device_c.post('/api/cameras/bulk/', data, format='json').status_code, 403)
        self.assertEqual(self.admin_c.post('/api/cameras/bulk/', data, format='json').status_code, 200)

    def test_post_api_still_works(self):
        # 중간 프로젝트 Post API 호환
        r = self.anon_c.get('/api_root/Post/')
        self.assertEqual(r.status_code, 200)
        self.assertIsInstance(r.json(), list)
        r = self.device_c.post('/api_root/Post/', {
            'title': 'person', 'text': 'person, ',
            'image': SimpleUploadedFile('a.jpg', jpeg_bytes(), content_type='image/jpeg')}, format='multipart')
        self.assertEqual(r.status_code, 201)


class CameraMapTest(SearchTestCase):
    def test_camera_bulk_upsert_and_list(self):
        data = {'cameras': [
            {'id': 'cam01', 'name': '중앙공원 입구', 'x': 12.5, 'y': -40.0, 'yaw_deg': 90.0, 'fov_deg': 65.0},
            {'id': 'cam02', 'name': '버스정류장 앞', 'x': 40.0, 'y': 10.0, 'yaw_deg': 180.0, 'fov_deg': 65.0,
             'active': False}]}
        r = self.admin_c.post('/api/cameras/bulk/', data, format='json')
        self.assertEqual(r.json(), {'created': 2, 'updated': 0})
        data['cameras'][0]['name'] = '중앙공원 정문'
        r = self.admin_c.post('/api/cameras/bulk/', data, format='json')
        self.assertEqual(r.json(), {'created': 0, 'updated': 2})
        cams = self.searcher_c.get('/api/cameras/').json()
        self.assertEqual(cams[0], {'id': 'cam01', 'name': '중앙공원 정문', 'x': 12.5, 'y': -40.0,
                                   'yaw_deg': 90.0, 'fov_deg': 65.0, 'active': True})
        self.assertFalse(cams[1]['active'])

    def test_camera_bulk_validation(self):
        r = self.admin_c.post('/api/cameras/bulk/', {'cameras': [{'id': 'cam01'}]}, format='json')
        self.assertEqual(r.status_code, 400)

    def test_places_api_removed(self):
        # 장소 목록(옛 수색 폼의 "마지막 목격 장소")은 삭제. 목격 장소는 카메라 이름·좌표
        self.assertEqual(self.searcher_c.get('/api/places/').status_code, 404)

    def test_map_upload_and_get(self):
        self.assertEqual(self.searcher_c.get('/api/map/').status_code, 404)
        make_camera('cam01', 1, 2)
        img = SimpleUploadedFile('map.png', jpeg_bytes(320, 200), content_type='image/jpeg')
        r = self.admin_c.post('/api/map/', {'image': img, 'origin_x': -80, 'origin_y': 80, 'px_per_m': 8},
                              format='multipart')
        self.assertEqual(r.status_code, 200, r.content)
        body = self.searcher_c.get('/api/map/').json()
        self.assertEqual((body['width_px'], body['height_px'], body['px_per_m']), (320, 200, 8.0))
        self.assertTrue(body['image_url'].startswith('http://testserver/media/maps/'))
        self.assertEqual(body['cameras'][0]['id'], 'cam01')
        # 다시 올리면 1개만 유지
        img2 = SimpleUploadedFile('map2.png', jpeg_bytes(100, 100), content_type='image/jpeg')
        self.admin_c.post('/api/map/', {'image': img2, 'origin_x': 0, 'origin_y': 0, 'px_per_m': 1},
                          format='multipart')
        self.assertEqual(MapInfo.objects.count(), 1)
        self.assertEqual(self.searcher_c.post('/api/map/', {}, format='multipart').status_code, 403)


class SightingUploadTest(SearchTestCase):
    def setUp(self):
        super().setUp()
        self.cam = make_camera('cam03', 40.0, 10.0, name='버스정류장 앞')

    def test_multipart_upload_returns_contract_shape(self):
        p = upload_payload('cam03', track='edge-1:cam03:a3f2-57')
        self.assertFalse({'client_uid', 'emb_text'} & set(p))  # 지금 계약: 둘 다 보내지 않음
        r = self.device_c.post('/api/sightings/', p, format='multipart')
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        self.assertEqual(set(body), SIGHTING_KEYS)
        self.assertEqual(body['camera'], {'id': 'cam03', 'name': '버스정류장 앞', 'x': 40.0, 'y': 10.0})
        self.assertEqual(body['track_id'], 'edge-1:cam03:a3f2-57')
        self.assertEqual(body['bbox'], [412, 120, 498, 356])
        self.assertEqual(body['attributes']['carry'], 'unknown')
        self.assertEqual(body['yolo_items'], ['umbrella'])
        self.assertEqual(body['frame_idx'], 2886)
        self.assertRegex(body['t_best'], ISO_MS)
        self.assertEqual(body['t_best'], iso(T0))
        # 이미지는 공개 /media/가 아니라 인증된 뷰 주소
        self.assertEqual(body['image_url'], f"http://testserver/api/sightings/{body['id']}/image/")
        self.assertEqual(body['frame_image_url'], f"http://testserver/api/sightings/{body['id']}/frame/")
        s = Sighting.objects.get()
        self.assertEqual(s.uploaded_by, self.device)
        self.assertEqual(len(bytes(s.emb_image)), DIM * 4)
        self.assertTrue(s.image.storage.exists(s.image.name))
        self.assertRegex(s.image.name, r'^sightings/\d{4}/\d{2}/\d{2}/cam03_[0-9a-f]{8}_crop\.jpg$')

    def test_resend_same_track_is_not_duplicated(self):
        # 재전송(응답을 못 받고 다시 보냄)도 같은 (edge_id, track_id)라 새 기록이 생기지 않음
        r1 = self.device_c.post('/api/sightings/', upload_payload('cam03', track='edge-1:cam03:a3f2-57'),
                                format='multipart')
        r2 = self.device_c.post('/api/sightings/', upload_payload('cam03', track='edge-1:cam03:a3f2-57'),
                                format='multipart')
        self.assertEqual((r1.status_code, r2.status_code), (201, 200))
        self.assertEqual(r1.json()['id'], r2.json()['id'])
        self.assertEqual(Sighting.objects.count(), 1)

    def test_old_client_fields_are_ignored(self):
        # 옛 에지가 client_uid·emb_text를 보내도 모르는 필드라 무시 (중복 판단은 트랙으로만)
        old = lambda track: dict(upload_payload('cam03', track=track), client_uid='same-uid',  # noqa: E731
                                 emb_text='not-checked')
        r1 = self.device_c.post('/api/sightings/', old('edge-1:cam03:a-1'), format='multipart')
        r2 = self.device_c.post('/api/sightings/', old('edge-1:cam03:a-2'), format='multipart')
        self.assertEqual((r1.status_code, r2.status_code), (201, 201), r2.content)
        self.assertEqual(Sighting.objects.count(), 2)

    def test_validation_errors(self):
        bad = {
            'camera_id': 'cam99',
            'attributes': '{"top_color": "rainbow"}',
            'bbox': '[1, 2, 3]',
            'emb_image': 'AAAA',
        }
        for field, value in bad.items():
            with self.subTest(field=field):
                p = upload_payload('cam03')
                p[field] = value
                r = self.device_c.post('/api/sightings/', p, format='multipart')
                self.assertEqual(r.status_code, 400)
                self.assertIn(field, r.json())
        p = upload_payload('cam03')
        del p['image']
        self.assertIn('image', self.device_c.post('/api/sightings/', p, format='multipart').json())
        self.assertFalse(Sighting.objects.exists())

    def test_list_filters_pagination_and_detail(self):
        cam1 = make_camera('cam01', 0, 0)
        for i in range(5):
            make_sighting(cam1, T0 + timedelta(minutes=i))
        make_sighting(self.cam, T0 + timedelta(minutes=10))
        r = self.searcher_c.get('/api/sightings/', {'camera': 'cam01', 'page_size': 2})
        body = r.json()
        self.assertEqual(set(body), {'count', 'next', 'previous', 'results'})
        self.assertEqual(body['count'], 5)
        self.assertEqual(len(body['results']), 2)
        self.assertTrue(body['next'].startswith('http://testserver/api/sightings/'))
        ts = [x['t_best'] for x in body['results']]
        self.assertEqual(ts, sorted(ts))  # t_best 오름차순
        r = self.searcher_c.get('/api/sightings/', {'from': iso(T0 + timedelta(minutes=2)),
                                                    'to': iso(T0 + timedelta(minutes=3))})
        self.assertEqual(r.json()['count'], 2)
        # '+'가 인코딩 안 된 채로 와도 처리
        r = self.searcher_c.get('/api/sightings/?from=2026-12-05T14:04:00+09:00')
        self.assertEqual(r.json()['count'], 2)
        self.assertEqual(self.searcher_c.get('/api/sightings/', {'from': 'yesterday'}).status_code, 400)
        # 'T' 대신 공백, 시간대 없음(KST)도 받음
        self.assertEqual(self.searcher_c.get('/api/sightings/', {'from': '2026-12-05 14:04'}).json()['count'], 2)
        sid = body['results'][0]['id']
        d = self.searcher_c.get(f'/api/sightings/{sid}/').json()
        self.assertEqual(set(d), SIGHTING_KEYS)
        self.assertEqual(self.searcher_c.get('/api/sightings/99999/').status_code, 404)
        self.assertEqual(self.searcher_c.get('/api/sightings/', {'page_size': 1000}).json()['count'], 6)

    def test_list_filter_by_edge_id(self):
        cam1 = make_camera('cam01', 0, 0)
        make_sighting(cam1, T0, edge_id='edge-1')
        evals = [make_sighting(cam1, T0 + timedelta(seconds=i), edge_id='edge-eval-S1').id for i in range(3)]
        body = self.searcher_c.get('/api/sightings/', {'edge_id': 'edge-eval-S1'}).json()
        self.assertEqual([r['id'] for r in body['results']], evals)
        self.assertTrue(all(r['edge_id'] == 'edge-eval-S1' for r in body['results']))
        body = self.searcher_c.get('/api/sightings/', {'edge_id': 'edge-eval-S1', 'camera': 'cam03'}).json()
        self.assertEqual(body['count'], 0)


class CaseApiTest(SearchTestCase):
    def setUp(self):
        super().setUp()
        self.v = Vec(7)
        self.cam = make_camera('cam01', 0, 0)
        self.target = self.v.rand()
        self.q = self.v.near(self.target, sigma=1.0)
        for i in range(3):
            make_sighting(self.cam, T0 + timedelta(seconds=60 * (i + 1)), TARGET_ATTRS, self.v.near(self.target))
        for i in range(4):
            make_sighting(self.cam, T0 + timedelta(seconds=45 * i), {'gender': 'female', 'top_color': 'red'})

    def test_create_case_shape(self):
        case = self.create_case()
        self.assertEqual(set(case), CASE_KEYS | {'candidates'})
        self.assertEqual(case['status'], 'active')
        self.assertEqual(case['query_attrs']['hat'], None)
        self.assertEqual(case['missing_time'], '2026-12-05T14:00:00.000+09:00')
        self.assertEqual(SearchCase.objects.get().created_by, self.searcher)

    def test_create_validation(self):
        r = self.searcher_c.post('/api/cases/', {'query_attrs': {'top_color': 'rainbow'}}, format='json')
        self.assertEqual(r.status_code, 400)
        r = self.searcher_c.post('/api/cases/', {'query_attrs': {'shoe': 'red'}}, format='json')
        self.assertEqual(r.status_code, 400)
        # 'unknown'은 null로, 제목이 없으면 "실종자 수색"
        r = self.searcher_c.post('/api/cases/', {'query_attrs': {'gender': 'unknown'}}, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertIsNone(r.json()['query_attrs']['gender'])
        self.assertEqual(r.json()['title'], '실종자 수색')

    def test_old_location_fields_are_ignored(self):
        # 옛 앱이 보내는 마지막 위치·반경은 오류 없이 무시하고 응답에도 없음
        r = self.searcher_c.post('/api/cases/', {'query_attrs': {}, 'last_x': 1.0, 'last_y': 2.0, 'radius_m': 300},
                                 format='json')
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(set(r.json()), CASE_KEYS | {'candidates'})
        r = self.searcher_c.post('/api/cases/', {'query_attrs': {}, 'last_x': 1.0}, format='json')
        self.assertEqual(r.status_code, 201, r.content)

    def test_list_excludes_candidates_and_filters_status(self):
        a = self.create_case(title='A')
        self.create_case(title='B')
        self.searcher_c.post(f"/api/cases/{a['id']}/close/")
        body = self.searcher_c.get('/api/cases/', {'status': 'active'}).json()
        self.assertEqual(body['count'], 1)
        self.assertEqual(set(body['results'][0]), CASE_KEYS)
        self.assertEqual(self.searcher_c.get('/api/cases/').json()['count'], 2)

    def test_search_jobs_and_embedding_ranks(self):
        case = self.create_case()
        jobs = self.device_c.get('/api/search-jobs/', {'status': 'pending'}).json()
        self.assertEqual(jobs, [{'id': case['id'], 'query_text_en': case['query_text_en'],
                                 'created_at': case['created_at']}])
        r = self.post_embedding(case['id'], self.q)
        self.assertEqual(r, {'emb_status': 'ready', 'num_candidates': 1})  # 속성이 안 맞는 행인은 최소 점수 미만
        self.assertEqual(self.device_c.get('/api/search-jobs/').json(), [])
        body = self.searcher_c.get(f"/api/cases/{case['id']}/").json()
        self.assertEqual(body['emb_status'], 'ready')
        top = body['candidates'][0]
        self.assertEqual(set(top), CANDIDATE_KEYS)
        self.assertEqual(top['num_sightings'], 3)
        self.assertEqual(set(top['rep_sighting']), SIGHTING_KEYS)

    def test_bad_embedding_is_rejected(self):
        case = self.create_case()
        r = self.device_c.post(f"/api/search-jobs/{case['id']}/embedding/",
                               {'emb': 'AAAA', 'emb_model': MODEL, 'emb_dim': 512}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('emb', r.json())
        self.assertEqual(SearchCase.objects.get().emb_status, 'pending')

    def test_without_embedding_case_waits_with_no_candidates_and_no_alerts(self):
        # 에지가 꺼져 있음: 오래 지나도 속성만으로 대신 랭킹하지 않음 → "임베딩 대기", 후보·알림 없음
        case = self.create_case()
        later = SearchCase.objects.get().created_at + timedelta(minutes=10)
        with mock.patch('django.utils.timezone.now', return_value=later):
            body = self.searcher_c.get(f"/api/cases/{case['id']}/").json()
            listed = self.searcher_c.get('/api/cases/').json()['results'][0]
        self.assertEqual((body['emb_status'], body['candidates']), ('pending', []))
        self.assertEqual(listed['emb_status'], 'pending')
        r = self.device_c.post('/api/sightings/', upload_payload('cam01', T0 + timedelta(seconds=600), TARGET_ATTRS,
                                                                self.v.near(self.target)), format='multipart')
        self.assertEqual(r.status_code, 201)
        self.assertFalse(CaseAlert.objects.exists())
        # 에지가 돌아와 기다리던 search-job을 가져가 임베딩을 보내면 그때 랭킹 (새로 올라온 기록까지)
        self.assertEqual([j['id'] for j in self.device_c.get('/api/search-jobs/').json()], [case['id']])
        self.assertEqual(self.post_embedding(case['id'], self.q)['num_candidates'], 1)
        top = self.searcher_c.get(f"/api/cases/{case['id']}/").json()['candidates'][0]
        self.assertEqual(top['num_sightings'], 4)

    def test_rerank_without_embedding_is_400(self):
        case = self.create_case()
        r = self.searcher_c.post(f"/api/cases/{case['id']}/rerank/")
        self.assertEqual(r.status_code, 400)
        self.assertIn('에지', r.json()['detail'])
        self.post_embedding(case['id'], self.q)
        r = self.searcher_c.post(f"/api/cases/{case['id']}/rerank/")
        self.assertEqual(r.status_code, 200)  # 점수는 늘 속성 + 외형
        self.assertGreater(r.json()['candidates'][0]['emb_score'], 0)

    def test_close_ends_as_closed(self):
        case = self.create_case()
        # 본문은 보지 않음 (발견은 "이 사람 맞음"으로만)
        r = self.searcher_c.post(f"/api/cases/{case['id']}/close/", {'status': 'found'}, format='json')
        self.assertEqual(r.json()['status'], 'closed')
        self.assertRegex(r.json()['closed_at'], ISO_MS)
        self.assertEqual(self.searcher_c.get('/api/cases/999/').status_code, 404)


class ConfirmTest(SearchTestCase):
    """이 사람 맞음 = 그 후보를 실종자로 표시하고 수색을 발견(found)으로 끝냄. 끝난 수색은 읽기만 가능"""

    def setUp(self):
        super().setUp()
        v = self.v = Vec(11)
        self.target = v.rand()
        self.q = v.near(self.target, sigma=1.0)
        cam1, cam2 = make_camera('cam01', 0, 0), make_camera('cam02', 50, 0)
        for t, cam in ((400, cam1), (500, cam2)):
            make_sighting(cam, T0 + timedelta(seconds=t), TARGET_ATTRS, v.near(self.target))
        # 속성은 같고 외형이 다른 사람 → 따로 후보
        other = v.rand()
        for t in (420, 520):
            make_sighting(cam1, T0 + timedelta(seconds=t), TARGET_ATTRS, v.near(other))
        self.case = self.create_case()
        self.post_embedding(self.case['id'], self.q)
        self.cands = self.searcher_c.get(f"/api/cases/{self.case['id']}/").json()['candidates']

    def test_confirm_marks_candidate_and_ends_case_as_found(self):
        self.assertGreaterEqual(len(self.cands), 2)
        top, second = self.cands[0], self.cands[1]
        r = self.searcher_c.post(f"/api/candidates/{second['id']}/confirm/")
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(set(body), CASE_KEYS | {'candidates'})
        self.assertEqual(body['status'], 'found')
        self.assertRegex(body['closed_at'], ISO_MS)
        flags = {c['id']: c['confirmed'] for c in body['candidates']}
        self.assertEqual(flags, {c['id']: c['id'] == second['id'] for c in self.cands})  # 그 후보만 confirmed
        # 동선은 검색 때 그대로 (확정이 기록을 더하지 않음)
        self.assertEqual({c['id']: c['num_sightings'] for c in body['candidates']},
                         {c['id']: c['num_sightings'] for c in self.cands})
        route = self.searcher_c.get(f"/api/candidates/{top['id']}/route/").json()
        self.assertEqual(set(route['points'][0]), {'t', 'camera_id', 'x', 'y', 'sighting'})

    def test_ended_case_is_read_only(self):
        cid, cand_id = self.case['id'], self.cands[0]['id']
        self.searcher_c.post(f'/api/candidates/{cand_id}/confirm/')
        for path in (f'/api/candidates/{cand_id}/confirm/', f'/api/candidates/{self.cands[1]["id"]}/confirm/',
                     f'/api/cases/{cid}/close/', f'/api/cases/{cid}/rerank/'):
            with self.subTest(path=path):
                r = self.searcher_c.post(path)
                self.assertEqual(r.status_code, 400)
                self.assertIn('이미 끝난 수색', r.json()['detail'])
        r = self.device_c.post(f'/api/search-jobs/{cid}/embedding/',
                               {'emb': encode_b64(self.q), 'emb_model': MODEL, 'emb_dim': DIM}, format='json')
        self.assertEqual(r.status_code, 400)
        case = SearchCase.objects.get()
        self.assertEqual(case.status, 'found')
        # 읽기는 그대로 (후보·동선·confirmed 표시)
        body = self.searcher_c.get(f'/api/cases/{cid}/').json()
        self.assertEqual([c['confirmed'] for c in body['candidates']][0], True)
        self.assertEqual(self.searcher_c.get(f'/api/candidates/{cand_id}/route/').status_code, 200)
        # 종료(closed)된 수색도 같음
        other = self.create_case()
        self.searcher_c.post(f"/api/cases/{other['id']}/close/")
        self.assertEqual(self.searcher_c.post(f"/api/cases/{other['id']}/close/").status_code, 400)

    def test_no_alerts_after_found(self):
        self.searcher_c.post(f"/api/candidates/{self.cands[0]['id']}/confirm/")
        r = self.device_c.post('/api/sightings/', upload_payload('cam01', T0 + timedelta(seconds=600), TARGET_ATTRS,
                                                                self.v.near(self.target)), format='multipart')
        self.assertEqual(r.status_code, 201)
        self.assertFalse(CaseAlert.objects.exists())


class AlertTest(SearchTestCase):
    def setUp(self):
        super().setUp()
        v = self.v = Vec(23)
        self.target = v.rand()
        self.q = v.near(self.target, sigma=1.0)
        self.cam1, self.cam2 = make_camera('cam01', 0, 0), make_camera('cam02', 60, 0)
        for i in range(2):
            make_sighting(self.cam1, T0 + timedelta(seconds=60 * (i + 1)), TARGET_ATTRS, v.near(self.target))
        for i in range(6):
            make_sighting(self.cam2, T0 + timedelta(seconds=30 * i), {'gender': 'female', 'top_color': 'red'}, v.rand())
        self.case = self.create_case()
        self.post_embedding(self.case['id'], self.q)

    def upload(self, **kw):
        r = self.device_c.post('/api/sightings/', upload_payload(**kw), format='multipart')
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def test_matching_upload_creates_alert(self):
        s = self.upload(cam='cam02', t=T0 + timedelta(seconds=600), attrs=TARGET_ATTRS,
                        img=self.v.near(self.target))
        self.upload(cam='cam02', t=T0 + timedelta(seconds=610), attrs={'gender': 'female', 'top_color': 'red'})
        alerts = self.searcher_c.get('/api/alerts/', {'since_id': 0}).json()
        self.assertEqual(len(alerts), 1)
        a = alerts[0]
        self.assertEqual(set(a), {'id', 'case_id', 'candidate_id', 'case_title', 'score', 'sighting', 'created_at',
                                  'seen'})
        self.assertEqual((a['case_id'], a['case_title'], a['seen']), (self.case['id'], '중앙공원 어르신 실종', False))
        self.assertEqual(a['sighting']['id'], s['id'])
        self.assertGreaterEqual(a['score'], 0.65)  # S >= ALERT_SCORE
        # since_id 이후 새 알림 없음, seen 처리
        self.assertEqual(self.searcher_c.get('/api/alerts/', {'since_id': a['id']}).json(), [])
        r = self.searcher_c.post(f"/api/alerts/{a['id']}/seen/")
        self.assertTrue(r.json()['seen'])

    def candidates(self):
        return self.searcher_c.get(f"/api/cases/{self.case['id']}/").json()['candidates']

    def test_new_sighting_joins_existing_candidate_or_becomes_new_person(self):
        before = self.candidates()
        top = before[0]
        self.assertEqual(top['num_sightings'], 2)  # cam01의 타깃 2건
        # 같은 사람(외형·속성 같음)이 60m 떨어진 cam02에 약 8분 뒤 → 1위 후보에 붙고, 알림도 그 후보를 가리킴
        s = self.upload(cam='cam02', t=T0 + timedelta(seconds=600), attrs=TARGET_ATTRS, img=self.v.near(self.target))
        after = self.candidates()
        self.assertEqual((len(after), after[0]['id'], after[0]['num_sightings']), (len(before), top['id'], 3))
        alert = self.searcher_c.get('/api/alerts/').json()[-1]
        self.assertEqual((alert['sighting']['id'], alert['candidate_id']), (s['id'], top['id']))
        # 옷차림·외형이 같아도 5km 떨어진 카메라에 몇 초 뒤 → 이동 불가능 → 새 후보(새 사람)로 목록에 추가
        make_camera('camFar', 5000, 0)
        far = self.upload(cam='camFar', t=T0 + timedelta(seconds=612), attrs=TARGET_ATTRS,
                          img=self.v.near(self.target))
        last = self.candidates()
        self.assertEqual(len(last), len(before) + 1)
        new = next(c for c in last if c['rep_sighting']['id'] == far['id'])
        self.assertEqual(new['num_sightings'], 1)
        self.assertEqual(self.searcher_c.get('/api/alerts/').json()[-1]['candidate_id'], new['id'])
        # 순위는 점수순으로 다시 매김
        self.assertEqual([c['rank'] for c in last], list(range(1, len(last) + 1)))
        self.assertEqual([c['score'] for c in last], sorted((c['score'] for c in last), reverse=True))

    def test_alerts_only_for_my_active_cases(self):
        self.upload(cam='cam02', t=T0 + timedelta(seconds=600), attrs=TARGET_ATTRS,
                    img=self.v.near(self.target))
        other = client_for(make_user('searcher2', 'searcher'))
        self.assertEqual(other.get('/api/alerts/').json(), [])
        alert_id = CaseAlert.objects.get().id
        self.assertEqual(other.post(f'/api/alerts/{alert_id}/seen/').status_code, 404)
        self.assertEqual(len(self.admin_c.get('/api/alerts/').json()), 1)
        self.searcher_c.post(f"/api/cases/{self.case['id']}/close/")
        self.assertEqual(self.searcher_c.get('/api/alerts/').json(), [])
        # 종료된 수색에는 새 알림 안 생김
        self.upload(cam='cam02', t=T0 + timedelta(seconds=700), attrs=TARGET_ATTRS,
                    img=self.v.near(self.target))
        self.assertEqual(CaseAlert.objects.count(), 1)

    def test_case_without_embedding_gets_no_alerts(self):
        # 검색어 임베딩이 없는 수색(에지가 아직 안 보냄)은 알림도 없음
        case2 = self.create_case(title='임베딩 없는 수색')
        self.upload(cam='cam01', t=T0 + timedelta(seconds=900), attrs=TARGET_ATTRS, img=self.v.near(self.target))
        self.assertFalse(CaseAlert.objects.filter(case_id=case2['id']).exists())
        self.assertTrue(CaseAlert.objects.filter(case_id=self.case['id']).exists())  # 임베딩이 있는 수색은 알림

    def test_upload_before_missing_time_does_not_alert(self):
        # 후보 범위는 시간 조건만: 실종 시각 − 30분보다 이른 기록은 알림 없음 (먼 카메라는 알림)
        self.upload(cam='cam01', t=T0 - timedelta(hours=2), attrs=TARGET_ATTRS, img=self.v.near(self.target))
        self.assertFalse(CaseAlert.objects.exists())
        make_camera('camFar', 5000, 0)
        self.upload(cam='camFar', t=T0 + timedelta(seconds=600), attrs=TARGET_ATTRS, img=self.v.near(self.target))
        self.assertEqual(CaseAlert.objects.count(), 1)

    def test_upload_does_not_fail_when_no_cases(self):
        SearchCase.objects.all().delete()
        self.upload(cam='cam01', t=timezone.now())
        self.assertFalse(CaseAlert.objects.exists())


class TrackUpsertTest(SearchTestCase):
    """긴 트랙: 같은 (edge_id, track_id) 재전송 → 기록 1개 갱신 (contracts §5.4)"""
    TRACK = 'edge-1:cam01:a3f2-57'

    def setUp(self):
        super().setUp()
        make_camera('cam01', 0, 0)
        self.v = Vec(31)

    def send(self, t_best, quality, attrs, t_start=None, t_end=None, **kw):
        p = upload_payload('cam01', t=t_best, attrs=attrs, track=self.TRACK, **kw)
        p['quality'] = quality
        if t_start:
            p['t_start'] = iso(t_start)
        if t_end:
            p['t_end'] = iso(t_end)
        return self.device_c.post('/api/sightings/', p, format='multipart')

    def first(self):
        r = self.send(T0 + timedelta(seconds=10), 0.5, TARGET_ATTRS,
                      t_start=T0, t_end=T0 + timedelta(seconds=20))
        self.assertEqual(r.status_code, 201, r.content)
        s = Sighting.objects.get()
        return r.json(), s.image.name, s.frame_image.name, bytes(s.emb_image)

    def test_lower_quality_only_widens_time_and_keeps_images(self):
        body1, crop, frame, emb = self.first()
        r = self.send(T0 + timedelta(seconds=30), 0.4, {'top_color': 'red'},
                      t_start=T0 + timedelta(seconds=5), t_end=T0 + timedelta(seconds=40))
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(body['id'], body1['id'])
        self.assertEqual(Sighting.objects.count(), 1)
        self.assertEqual(body['t_start'], iso(T0))  # min
        self.assertEqual(body['t_end'], iso(T0 + timedelta(seconds=40)))  # max
        self.assertEqual(body['t_best'], body1['t_best'])
        self.assertEqual(body['attributes'], body1['attributes'])
        self.assertEqual(body['quality'], 0.5)
        s = Sighting.objects.get()
        self.assertEqual((s.image.name, s.frame_image.name, bytes(s.emb_image)), (crop, frame, emb))
        self.assertTrue(s.image.storage.exists(crop))

    def test_higher_quality_replaces_best_shot_and_deletes_old_files(self):
        body1, crop, frame, emb = self.first()
        new_attrs = {**TARGET_ATTRS, 'bag': 'backpack'}
        r = self.send(T0 + timedelta(seconds=35), 0.9, new_attrs, t_end=T0 + timedelta(seconds=45))
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(body['id'], body1['id'])
        self.assertEqual(body['quality'], 0.9)
        self.assertEqual(body['t_best'], iso(T0 + timedelta(seconds=35)))
        self.assertEqual(body['t_start'], iso(T0))
        self.assertEqual(body['attributes']['bag'], 'backpack')
        s = Sighting.objects.get()
        self.assertNotEqual(s.image.name, crop)
        self.assertNotEqual(bytes(s.emb_image), emb)
        storage = s.image.storage
        self.assertFalse(storage.exists(crop))
        self.assertFalse(storage.exists(frame))
        self.assertTrue(storage.exists(s.image.name))
        self.assertTrue(storage.exists(s.frame_image.name))

    def test_race_on_same_track_updates_existing(self):
        # 같은 트랙 두 요청이 동시에 옴: 조회 때는 없었는데 다른 요청이 먼저 저장 → DB 제약(IntegrityError) → 그 기록을 갱신
        body1, crop, _, _ = self.first()
        with mock.patch.object(Sighting.objects, 'filter') as lookup:
            lookup.return_value.first.return_value = None  # 조회에서 못 찾은 것처럼
            r = self.send(T0 + timedelta(seconds=35), 0.9, TARGET_ATTRS)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['id'], body1['id'])
        s = Sighting.objects.get()
        self.assertEqual(s.quality, 0.9)
        self.assertNotEqual(s.image.name, crop)

    def test_same_track_id_from_other_edge_is_separate(self):
        self.first()
        p = upload_payload('cam01', track=self.TRACK)
        p['edge_id'] = 'edge-eval-S1'
        self.assertEqual(self.device_c.post('/api/sightings/', p, format='multipart').status_code, 201)
        self.assertEqual(Sighting.objects.count(), 2)

    def test_db_constraint(self):
        from django.db import IntegrityError, transaction
        s = make_sighting(Camera.objects.get(code='cam01'), T0, track='edge-1:cam01:1')
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_sighting(s.camera, T0, track='edge-1:cam01:1')

    def test_alert_not_duplicated_and_rematched_after_update(self):
        case = self.create_case()
        q = self.v.rand()
        self.post_embedding(case['id'], q)
        img = self.v.at_cos(q, 0.35)  # 외형 점수 1 → S = 0.55·속성 + 0.45
        # 처음엔 속성이 안 맞아(S ≈ 0.55) 알림 없음
        self.send(T0 + timedelta(seconds=10), 0.5, {'gender': 'female', 'top_color': 'red'}, img=img)
        self.assertFalse(CaseAlert.objects.exists())
        # 더 좋은 베스트샷이 오면서 속성이 맞음 → 다시 매칭해 알림 생성
        self.send(T0 + timedelta(seconds=30), 0.8, TARGET_ATTRS, img=img)
        self.assertEqual(CaseAlert.objects.filter(case_id=case['id']).count(), 1)
        # 또 갱신돼도 같은 (수색, 기록) 알림은 하나만
        self.send(T0 + timedelta(seconds=50), 0.95, TARGET_ATTRS, img=img)
        self.send(T0 + timedelta(seconds=55), 0.6, TARGET_ATTRS, img=img)
        self.assertEqual(CaseAlert.objects.count(), 1)
        self.assertEqual(Sighting.objects.count(), 1)
        alerts = self.searcher_c.get('/api/alerts/').json()
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]['sighting']['quality'], 0.95)


class AlertScoreTest(SearchTestCase):
    """알림 = 그 기록의 S(랭킹과 같은 점수) >= ALERT_SCORE 0.65. 고정 구간이라 수색 안 다른 기록과 상관없음 (리뷰 B5)"""

    def setUp(self):
        super().setUp()
        self.v = Vec(41)
        make_camera('cam01', 0, 0)
        self.q = self.v.rand()
        self.case = self.create_case()
        self.post_embedding(self.case['id'], self.q)  # 기록이 하나도 없을 때 임베딩 도착 → 범위 정보 없음

    def upload(self, attrs, cos, sec):
        p = upload_payload('cam01', t=T0 + timedelta(seconds=sec), attrs=attrs, img=self.v.at_cos(self.q, cos))
        self.assertEqual(self.device_c.post('/api/sightings/', p, format='multipart').status_code, 201)

    def test_weak_match_does_not_alert(self):
        # 첫 기록(코사인 0.10) 뒤에 속성 0.56·코사인 0.29(외형 0.7)인 사람 → S = 0.55·0.56 + 0.45·0.7 ≈ 0.62 → 알림 없음
        # (예전 min-max에서는 기록이 적을 때 외형이 1.0으로 늘어나 S≈0.80 오탐)
        self.upload({'gender': 'female', 'top_color': 'red'}, 0.10, 60)
        partial = {**TARGET_ATTRS, 'top_color': 'red', 'bottom_color': 'unknown', 'carry': 'unknown'}
        self.upload(partial, 0.29, 120)
        self.assertFalse(CaseAlert.objects.exists())
        # 속성이 다 맞고 코사인 0.2(외형 0.25) → S = 0.55 + 0.45·0.25 ≈ 0.66 → 알림, 알림 점수 = S
        self.upload(TARGET_ATTRS, 0.20, 180)
        self.assertAlmostEqual(CaseAlert.objects.get().score, 0.6625, places=3)

    def test_good_attributes_but_unrelated_appearance_does_not_alert(self):
        # 속성은 다 맞지만 외형 코사인 0.05 → S = 0.55 < 0.65
        self.upload(TARGET_ATTRS, 0.05, 60)
        self.assertFalse(CaseAlert.objects.exists())


class SightingImageTest(SearchTestCase):
    """CCTV 이미지는 인증된 뷰로만 (리뷰 B10)"""

    def setUp(self):
        super().setUp()
        self.s = make_sighting(make_camera('cam01', 0, 0), T0)
        self.url = f'/api/sightings/{self.s.pk}/image/'

    def test_searcher_gets_jpeg_with_token(self):
        r = self.searcher_c.get(self.url)
        self.assertEqual((r.status_code, r['Content-Type']), (200, 'image/jpeg'))
        self.assertEqual(b''.join(r.streaming_content), self.s.image.read())
        r = self.searcher_c.get(f'/api/sightings/{self.s.pk}/frame/', HTTP_ACCEPT='image/*')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.admin_c.get(self.url).status_code, 200)

    def test_others_are_rejected(self):
        self.assertEqual(self.anon_c.get(self.url).status_code, 401)
        self.assertEqual(self.device_c.get(self.url).status_code, 403)
        self.assertEqual(self.searcher_c.get('/api/sightings/99999/image/').status_code, 404)

    def test_response_has_no_media_url(self):
        body = self.searcher_c.get(f'/api/sightings/{self.s.pk}/').json()
        self.assertNotIn('/media/', body['image_url'] + body['frame_image_url'])


class CaseOwnershipTest(SearchTestCase):
    """수색·후보는 만든 사람과 관리자만 (리뷰 B7)"""

    def setUp(self):
        super().setUp()
        v = Vec(5)
        make_sighting(make_camera('cam01', 0, 0), T0 + timedelta(seconds=60), TARGET_ATTRS, v.rand())
        self.case = self.create_case()
        self.post_embedding(self.case['id'], v.rand())
        self.cand_id = self.searcher_c.get(f"/api/cases/{self.case['id']}/").json()['candidates'][0]['id']
        self.other = client_for(make_user('searcher2', 'searcher'))

    def test_other_searcher_gets_404(self):
        cid = self.case['id']
        self.assertEqual(self.other.get('/api/cases/').json()['count'], 0)
        self.assertEqual(self.other.get(f'/api/cases/{cid}/').status_code, 404)
        self.assertEqual(self.other.post(f'/api/cases/{cid}/rerank/').status_code, 404)
        self.assertEqual(self.other.post(f'/api/cases/{cid}/close/').status_code, 404)
        self.assertEqual(self.other.get(f'/api/candidates/{self.cand_id}/route/').status_code, 404)
        self.assertEqual(self.other.post(f'/api/candidates/{self.cand_id}/confirm/').status_code, 404)
        self.assertEqual(SearchCase.objects.get().status, 'active')

    def test_owner_and_admin_can_access(self):
        cid = self.case['id']
        self.assertEqual(self.searcher_c.get('/api/cases/').json()['count'], 1)
        self.assertEqual(self.admin_c.get('/api/cases/').json()['count'], 1)
        self.assertEqual(self.admin_c.get(f'/api/cases/{cid}/').status_code, 200)
        self.assertEqual(self.admin_c.get(f'/api/candidates/{self.cand_id}/route/').status_code, 200)
        r = self.admin_c.post(f'/api/candidates/{self.cand_id}/confirm/')
        self.assertEqual(r.json()['status'], 'found')


class BrowsableApiTest(SearchTestCase):
    """브라우저(DRF HTML) 화면이 500 없이 열림 (리뷰 B9)"""

    def test_html_pages(self):
        for client in (self.admin_c, self.searcher_c, self.device_c):
            for path in ('/api/cases/', '/api/sightings/', '/api/me/'):
                with self.subTest(path=path):
                    r = client.get(path, HTTP_ACCEPT='text/html')
                    self.assertIn(r.status_code, (200, 403))
                    self.assertNotEqual(r.status_code, 500)
        self.assertEqual(self.searcher_c.get('/api/cases/', HTTP_ACCEPT='text/html').status_code, 200)
        self.assertEqual(self.device_c.get('/api/sightings/', HTTP_ACCEPT='text/html').status_code, 403)
        self.assertEqual(self.admin_c.get('/api/sightings/', HTTP_ACCEPT='text/html').status_code, 200)
