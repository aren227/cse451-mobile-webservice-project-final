import os
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.contrib.auth.models import User
from django.core.management import CommandError, call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token

from search.models import Camera, Candidate, CandidateSighting, SearchCase, Sighting
from search.permissions import role_of

from .helpers import T0, SearchTestCase, cleanup_media, make_camera, make_sighting


def tearDownModule():
    cleanup_media()


class SeedDemoTest(TestCase):
    def test_creates_role_accounts_and_prints_tokens(self):
        out = StringIO()
        with mock.patch.dict(os.environ, {'DEMO_PASSWORD': 'pw-from-env'}):
            call_command('seed_demo', stdout=out)
        for username, role in (('admin', 'admin'), ('edge1', 'device'), ('searcher1', 'searcher')):
            user = User.objects.get(username=username)
            self.assertEqual(role_of(user), role)
            self.assertTrue(user.check_password('pw-from-env'))
            self.assertIn(Token.objects.get(user=user).key, out.getvalue())
        # 다시 실행해도 계정은 그대로, 비밀번호만 새 값으로
        with mock.patch.dict(os.environ, {'DEMO_PASSWORD': 'pw-changed'}):
            call_command('seed_demo', stdout=StringIO())
        self.assertEqual(User.objects.count(), 3)
        self.assertTrue(User.objects.get(username='edge1').check_password('pw-changed'))

    def test_requires_demo_password(self):
        # 기본 비밀번호 없음: DEBUG 여부와 상관없이 DEMO_PASSWORD가 없으면 거부
        env = {k: v for k, v in os.environ.items() if k != 'DEMO_PASSWORD'}
        for debug in (True, False):
            with mock.patch.dict(os.environ, env, clear=True), self.settings(DEBUG=debug):
                with self.assertRaises(CommandError):
                    call_command('seed_demo', stdout=StringIO())
        self.assertFalse(User.objects.exists())


class PurgeTest(SearchTestCase):
    def setUp(self):
        super().setUp()
        cam = make_camera('cam01', 0, 0)
        now = timezone.now()
        self.old_free = make_sighting(cam, T0)
        self.old_cand = make_sighting(cam, T0)
        self.old_alert = make_sighting(cam, T0)
        self.old_closed = make_sighting(cam, T0)
        self.recent = make_sighting(cam, T0)
        Sighting.objects.exclude(pk=self.recent.pk).update(created_at=now - timedelta(days=10))
        Sighting.objects.filter(pk=self.recent.pk).update(created_at=now - timedelta(days=1))

        active = SearchCase.objects.create(title='진행 중', query_attrs={})
        cand = Candidate.objects.create(case=active, rank=1, score=0.9, rep_sighting=self.old_cand)
        CandidateSighting.objects.create(candidate=cand, sighting=self.old_cand)
        CandidateSighting.objects.create(candidate=cand, sighting=self.old_alert, score=0.8, live=True)  # 알림
        # 최근에 종료된 수색의 기록은 보호 안 함, 30일 넘게 지난 종료 수색은 삭제
        recent_closed = SearchCase.objects.create(title='최근 종료', query_attrs={}, status='found',
                                                  closed_at=now - timedelta(days=5))
        c2 = Candidate.objects.create(case=recent_closed, rank=1, score=0.5)
        CandidateSighting.objects.create(candidate=c2, sighting=self.old_closed)
        self.old_case = SearchCase.objects.create(title='오래된 종료', query_attrs={}, status='closed',
                                                  closed_at=now - timedelta(days=40))
        self.recent_closed = recent_closed
        self.active = active

    def test_purge_keeps_active_links(self):
        crop_name = self.old_free.image.name
        storage = self.old_free.image.storage
        self.assertTrue(storage.exists(crop_name))

        out = StringIO()
        call_command('purge_sightings', '--days', '7', stdout=out)

        remaining = set(Sighting.objects.values_list('id', flat=True))
        self.assertEqual(remaining, {self.old_cand.id, self.old_alert.id, self.recent.id})
        self.assertFalse(storage.exists(crop_name))  # 이미지 파일도 삭제
        self.assertEqual(set(SearchCase.objects.values_list('id', flat=True)),
                         {self.active.id, self.recent_closed.id})
        self.assertIn('목격 기록 2건', out.getvalue())

    def test_dry_run_deletes_nothing(self):
        out = StringIO()
        call_command('purge_sightings', '--dry-run', stdout=out)
        self.assertEqual(Sighting.objects.count(), 5)
        self.assertEqual(SearchCase.objects.count(), 3)
        self.assertIn('2건', out.getvalue())


class ClearSightingsTest(SearchTestCase):
    def setUp(self):
        super().setUp()
        cam = make_camera('cam01', 0, 0)
        self.demo = make_sighting(cam, T0, edge_id='edge-1')
        self.evals = [make_sighting(cam, T0, edge_id='edge-eval-S1') for _ in range(2)]
        self.case = SearchCase.objects.create(title='평가 수색', query_attrs={})
        cand = Candidate.objects.create(case=self.case, rank=1, score=0.9, rep_sighting=self.evals[0])
        CandidateSighting.objects.create(candidate=cand, sighting=self.evals[0])
        CandidateSighting.objects.create(candidate=cand, sighting=self.evals[1], score=0.8, live=True)  # 알림

    def test_clear_one_edge_keeps_others_and_cases(self):
        name = self.evals[0].image.name
        storage = self.evals[0].image.storage
        out = StringIO()
        call_command('clear_sightings', '--edge-id', 'edge-eval-S1', stdout=out)
        self.assertEqual(list(Sighting.objects.values_list('id', flat=True)), [self.demo.id])
        self.assertFalse(storage.exists(name))  # 이미지 파일도 삭제
        self.assertTrue(SearchCase.objects.filter(pk=self.case.pk).exists())
        self.assertFalse(Candidate.objects.exists())  # 기록이 없어진 빈 후보는 정리
        self.assertFalse(CandidateSighting.objects.exists())  # 알림(live 연결)도 같이
        self.assertIn('2건', out.getvalue())

    def test_clear_all_with_cases(self):
        call_command('clear_sightings', '--with-cases', stdout=StringIO())
        self.assertFalse(Sighting.objects.exists())
        self.assertFalse(SearchCase.objects.exists())
        self.assertFalse(Candidate.objects.exists())
        self.assertEqual(Camera.objects.count(), 1)  # 카메라·지도는 그대로
