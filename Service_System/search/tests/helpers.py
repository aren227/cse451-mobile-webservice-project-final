"""search 테스트 공통: 역할별 계정, 목격 기록 만들기"""
import itertools
import json
import shutil
import tempfile
from datetime import datetime, timedelta
from io import BytesIO
from zoneinfo import ZoneInfo

from django.contrib.auth.models import Group, User
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from search.models import Camera, Sighting
from search.serializers import iso
from search.vocab import FIELDS, build_sentence

KST = ZoneInfo('Asia/Seoul')
T0 = datetime(2026, 12, 5, 14, 0, 0, tzinfo=KST)

TARGET_ATTRS = {'gender': 'male', 'age_group': 'senior', 'top_type': 'padding', 'top_color': 'gray',
                'bottom_type': 'pants', 'bottom_color': 'black', 'hat': 'none', 'bag': 'none', 'carry': 'cane'}
QUERY_ATTRS = {**TARGET_ATTRS, 'hat': None, 'bag': None}

_counter = itertools.count(1)
TEMP_MEDIA = tempfile.mkdtemp()


def jpeg_bytes(w=16, h=32, color='gray'):
    buf = BytesIO()
    Image.new('RGB', (w, h), color).save(buf, 'JPEG')
    return buf.getvalue()


def full_attrs(attrs=None):
    a = {f: 'unknown' for f in FIELDS}
    a.update(attrs or {})
    return a


def make_camera(code, x, y, name=None):
    return Camera.objects.create(code=code, name=name or f'{code} 카메라', x=x, y=y)


def make_sighting(camera, t, attrs=None, track=None, edge_id='edge-1', dur=2):
    """t 앞뒤 dur초 트랙 (같은 카메라 기록끼리 시간이 겹치면 같은 사람 아님)"""
    n = next(_counter)
    attrs = full_attrs(attrs)
    return Sighting.objects.create(
        camera=camera, edge_id=edge_id,
        track_id=track or f'{edge_id}:{camera.code}:{n}',
        t_start=t - timedelta(seconds=dur), t_end=t + timedelta(seconds=dur), t_best=t,
        frame_w=1280, frame_h=720, bbox=[412, 120, 498, 356], attributes=attrs,
        description_ko='테스트 목격', sentence_en=build_sentence(attrs),
        image=ContentFile(jpeg_bytes(), name='crop.jpg'),
        frame_image=ContentFile(jpeg_bytes(64, 36), name='frame.jpg'))


def upload_payload(cam='cam01', t=T0, attrs=None, track=None):
    attrs = full_attrs(attrs)
    return {
        'camera_id': cam,
        'edge_id': 'edge-1',
        'track_id': track or f'edge-1:{cam}:{next(_counter)}',
        't_start': iso(t - timedelta(seconds=2)),
        't_end': iso(t + timedelta(seconds=6)),
        't_best': iso(t),
        'frame_idx': 2886,
        'frame_w': 1280,
        'frame_h': 720,
        'bbox': json.dumps([412, 120, 498, 356]),
        'attributes': json.dumps(attrs),
        'description_ko': '회색 패딩과 검정 바지를 입고 지팡이를 든 노년 남성',
        'sentence_en': build_sentence(attrs),
        'yolo_items': json.dumps(['umbrella']),
        'quality': 0.81,
        'image': SimpleUploadedFile('crop.jpg', jpeg_bytes(), content_type='image/jpeg'),
        'frame_image': SimpleUploadedFile('frame.jpg', jpeg_bytes(64, 36), content_type='image/jpeg'),
    }


def make_user(username, group=None, staff=False):
    user = User.objects.create_user(username, password='pass1234!', is_staff=staff, is_superuser=staff)
    if group:
        user.groups.add(Group.objects.get_or_create(name=group)[0])
    Token.objects.create(user=user)
    return user


def client_for(user=None):
    c = APIClient()
    if user is not None:
        c.credentials(HTTP_AUTHORIZATION='Token ' + user.auth_token.key)
    return c


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class SearchTestCase(TestCase):
    """역할별 계정(admin / edge1 / searcher1)과 클라이언트가 준비된 테스트"""

    @classmethod
    def setUpTestData(cls):
        cls.admin = make_user('admin', staff=True)
        cls.device = make_user('edge1', 'device')
        cls.searcher = make_user('searcher1', 'searcher')

    def setUp(self):
        self.admin_c = client_for(self.admin)
        self.device_c = client_for(self.device)
        self.searcher_c = client_for(self.searcher)
        self.anon_c = client_for()

    def create_case(self, client=None, **overrides):
        data = {'title': '중앙공원 어르신 실종', 'query_attrs': QUERY_ATTRS, 'missing_time': iso(T0)}
        data.update(overrides)
        r = (client or self.searcher_c).post('/api/cases/', data, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()


def cleanup_media():
    shutil.rmtree(TEMP_MEDIA, ignore_errors=True)
