"""search 테스트 공통: 역할별 계정, 가짜 임베딩, 목격 기록 만들기"""
import itertools
import json
import shutil
import tempfile
from datetime import datetime, timedelta
from io import BytesIO
from zoneinfo import ZoneInfo

import numpy as np
from django.contrib.auth.models import Group, User
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from search.embeddings import encode_b64, normalize, to_bytes
from search.models import Camera, Sighting
from search.serializers import iso
from search.vocab import FIELDS, build_sentence

KST = ZoneInfo('Asia/Seoul')
T0 = datetime(2026, 12, 5, 14, 0, 0, tzinfo=KST)
MODEL = 'open_clip:ViT-B-32:laion2b_s34b_b79k'
DIM = 64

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


class Vec:
    """재현 가능한 가짜 CLIP 임베딩"""

    def __init__(self, seed=0, dim=DIM):
        self.rng = np.random.default_rng(seed)
        self.dim = dim

    def rand(self):
        return normalize(self.rng.normal(size=self.dim))

    def near(self, base, sigma=0.25):
        # 같은 사람: base + 작은 잡음 (코사인 ≈ 0.94)
        return normalize(np.asarray(base) + self.rng.normal(size=self.dim) / np.sqrt(self.dim) * sigma)

    def at_cos(self, q, c):
        # q와 코사인이 정확히 c인 벡터 (실제 CLIP처럼 0.2~0.35 값을 만들 때)
        q = normalize(q)
        u = self.rng.normal(size=self.dim)
        u = normalize(u - (u @ q) * q)
        return normalize(c * q + np.sqrt(1 - c * c) * u)


def make_camera(code, x, y, name=None):
    return Camera.objects.create(code=code, name=name or f'{code} 카메라', x=x, y=y)


def make_sighting(camera, t, attrs=None, img=None, track=None, model=MODEL, vec=None, edge_id='edge-1'):
    vec = vec or Vec(next(_counter))
    img = vec.rand() if img is None else normalize(img)
    n = next(_counter)
    attrs = full_attrs(attrs)
    return Sighting.objects.create(
        camera=camera, edge_id=edge_id,
        track_id=track or f'{edge_id}:{camera.code}:{n}',
        t_start=t - timedelta(seconds=2), t_end=t + timedelta(seconds=2), t_best=t,
        frame_w=1280, frame_h=720, bbox=[412, 120, 498, 356], attributes=attrs,
        description_ko='테스트 목격', sentence_en=build_sentence(attrs),
        emb_model=model, emb_dim=len(img), emb_image=to_bytes(img),
        image=ContentFile(jpeg_bytes(), name='crop.jpg'),
        frame_image=ContentFile(jpeg_bytes(64, 36), name='frame.jpg'))


def upload_payload(cam='cam01', t=T0, attrs=None, img=None, track=None, model=MODEL, vec=None):
    vec = vec or Vec(next(_counter))
    img = vec.rand() if img is None else img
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
        'emb_image': encode_b64(img),
        'emb_model': model,
        'emb_dim': len(img),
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
        data = {'title': '중앙공원 어르신 실종', 'query_attrs': QUERY_ATTRS, 'missing_time': iso(T0),
                'last_x': 0.0, 'last_y': 0.0, 'radius_m': 300}
        data.update(overrides)
        r = (client or self.searcher_c).post('/api/cases/', data, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def post_embedding(self, case_id, q, model=MODEL):
        r = self.device_c.post(f'/api/search-jobs/{case_id}/embedding/',
                               {'emb': encode_b64(q), 'emb_model': model, 'emb_dim': len(q)}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()


def cleanup_media():
    shutil.rmtree(TEMP_MEDIA, ignore_errors=True)
