from datetime import timedelta

from django.test import Client
from django.urls import reverse

from .helpers import T0, TARGET_ATTRS, SearchTestCase, cleanup_media, make_camera, make_sighting


def tearDownModule():
    cleanup_media()


class SightingBlogTest(SearchTestCase):
    """목격 기록 Image blog 화면"""

    def setUp(self):
        super().setUp()
        self.cam1 = make_camera('cam01', 0, 0, name='중앙공원 입구')
        self.cam2 = make_camera('cam02', 50, 0, name='버스정류장 앞')
        self.s1 = make_sighting(self.cam1, T0 + timedelta(minutes=1), TARGET_ATTRS)
        self.s2 = make_sighting(self.cam2, T0 + timedelta(minutes=30))
        self.web = Client()
        self.img1, self.img2 = (reverse('sighting-image', args=[x.pk]) for x in (self.s1, self.s2))

    def test_login_required(self):
        r = self.web.get('/sightings/')
        self.assertRedirects(r, '/accounts/login/?next=/sightings/')
        self.assertEqual(self.web.get('/accounts/login/').status_code, 200)

    def test_device_account_is_forbidden(self):
        self.web.force_login(self.device)
        self.assertEqual(self.web.get('/sightings/').status_code, 403)

    def test_login_form_then_list(self):
        r = self.web.post('/accounts/login/', {'username': 'searcher1', 'password': 'pass1234!'})
        self.assertRedirects(r, '/sightings/')
        r = self.web.get('/sightings/')
        self.assertEqual(r.status_code, 200)
        self.assertTemplateUsed(r, 'search/sighting_list.html')
        self.assertTemplateUsed(r, 'blog/base.html')
        self.assertContains(r, self.img1)
        self.assertContains(r, self.img2)
        self.assertNotContains(r, '/media/')  # CCTV 이미지는 공개 URL 없음
        self.assertContains(r, '로그아웃')

    def test_filters(self):
        self.web.force_login(self.searcher)
        r = self.web.get('/sightings/', {'camera': 'cam02'})
        self.assertNotContains(r, self.img1)
        self.assertContains(r, self.img2)
        r = self.web.get('/sightings/', {'from': '2026-12-05T14:10', 'to': '2026-12-05T15:00'})
        self.assertEqual(list(r.context['page_obj']), [self.s2])

    def test_detail_shows_crop_frame_and_attributes(self):
        self.web.force_login(self.searcher)
        r = self.web.get(f'/sightings/{self.s1.pk}/')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, self.img1)
        self.assertContains(r, reverse('sighting-frame', args=[self.s1.pk]))
        # 세션 로그인으로 이미지도 받아짐 (<img> 태그)
        img = self.web.get(self.img1, HTTP_ACCEPT='image/avif,image/webp,image/*,*/*;q=0.8')
        self.assertEqual((img.status_code, img['Content-Type']), (200, 'image/jpeg'))
        for text in ('상의 색', '회색', '패딩', '지팡이', '노년(60대+)', '중앙공원 입구'):
            self.assertContains(r, text)
        self.assertEqual(self.web.get('/sightings/99999/').status_code, 404)

    def test_post_blog_still_works_with_nav(self):
        r = self.web.get('/')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, '/sightings/')
        self.assertContains(r, '로그인')
