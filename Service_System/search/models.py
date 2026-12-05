import os
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

from .scoring import conf


class Camera(models.Model):
    code = models.CharField('카메라 ID', max_length=32, unique=True)  # cam01
    name = models.CharField('이름', max_length=100)
    x = models.FloatField(default=0.0)  # 월드 x (m)
    y = models.FloatField(default=0.0)  # 월드 y = Unity z (m)
    yaw_deg = models.FloatField(default=0.0)
    fov_deg = models.FloatField(default=65.0)  # 세로 화각
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ['code']

    def __str__(self):
        return f'{self.code} {self.name}'


class Place(models.Model):
    """장소 이름 → 좌표 (앱 수색 폼의 "마지막 목격 장소" 목록)"""
    name = models.CharField(max_length=100, unique=True)
    x = models.FloatField()
    y = models.FloatField()

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class MapInfo(models.Model):
    """위에서 본 지도 이미지 + 좌표 변환값 (1개만 사용, 가장 최근 것)"""
    image = models.ImageField(upload_to='maps/')
    origin_x = models.FloatField()
    origin_y = models.FloatField()
    px_per_m = models.FloatField()
    width_px = models.IntegerField(null=True, blank=True)
    height_px = models.IntegerField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def current(cls):
        return cls.objects.order_by('-updated_at', '-id').first()

    def __str__(self):
        return f'지도 {self.image.name}'


def _sighting_path(instance, filename, suffix):
    # sightings/YYYY/MM/DD/cam03_1a2b3c4d_crop.jpg (1a2b3c4d = 임의 uuid4 앞 8자리)
    ext = os.path.splitext(filename)[1].lower() or '.jpg'
    day = timezone.localtime().strftime('%Y/%m/%d')
    code = instance.camera.code if instance.camera_id else 'cam'
    return f'sightings/{day}/{code}_{uuid.uuid4().hex[:8]}_{suffix}{ext}'


def crop_upload_to(instance, filename):
    return _sighting_path(instance, filename, 'crop')


def frame_upload_to(instance, filename):
    return _sighting_path(instance, filename, 'frame')


class Sighting(models.Model):
    """에지가 올린 목격 기록 (트랙 1개 = 베스트샷 1장)"""
    camera = models.ForeignKey(Camera, on_delete=models.CASCADE, related_name='sightings')
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name='+')
    edge_id = models.CharField(max_length=64)
    track_id = models.CharField(max_length=128, db_index=True)
    t_start = models.DateTimeField()
    t_end = models.DateTimeField()
    t_best = models.DateTimeField(db_index=True)
    frame_idx = models.IntegerField(null=True, blank=True)
    frame_w = models.IntegerField()
    frame_h = models.IntegerField()
    bbox = models.JSONField()  # [x1, y1, x2, y2]
    attributes = models.JSONField()  # 9개 필드, 값은 어휘 또는 "unknown"
    description_ko = models.TextField(blank=True, default='')
    sentence_en = models.TextField()
    yolo_items = models.JSONField(default=list, blank=True)
    quality = models.FloatField(null=True, blank=True)
    # L2 정규화 float32 little-endian 바이트 (응답에는 안 넣음)
    emb_model = models.CharField(max_length=128)
    emb_dim = models.IntegerField()
    emb_image = models.BinaryField()  # 베스트샷 크롭의 CLIP 이미지 임베딩 (외형)
    image = models.ImageField(upload_to=crop_upload_to)
    frame_image = models.ImageField(upload_to=frame_upload_to)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['t_best', 'id']
        # 한 트랙 = 기록 1개 (긴 트랙은 같은 track_id로 다시 보내면 갱신)
        constraints = [models.UniqueConstraint(fields=['edge_id', 'track_id'], name='uniq_sighting_edge_track')]

    def __str__(self):
        return f'#{self.pk} {self.camera.code} {timezone.localtime(self.t_best):%m-%d %H:%M:%S}'


def default_radius_m():
    return conf()['DEFAULT_RADIUS_M']


class SearchCase(models.Model):
    # found = "이 사람 맞음"으로 끝냄, closed = 찾지 못하고 끝냄. 끝난 수색은 읽기만 가능
    STATUS_CHOICES = [('active', '진행 중'), ('found', '발견'), ('closed', '종료')]
    # pending = 에지가 검색어 임베딩을 아직 안 보냄(후보 없음) / ready = 임베딩을 받아 랭킹까지 끝남
    EMB_STATUS_CHOICES = [('pending', '임베딩 대기'), ('ready', '준비됨')]

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name='search_cases')
    title = models.CharField(max_length=200)
    query_attrs = models.JSONField(default=dict)  # 9개 필드, 미지정은 null
    query_text_en = models.TextField(blank=True, default='')
    missing_time = models.DateTimeField(null=True, blank=True)
    last_x = models.FloatField(null=True, blank=True)
    last_y = models.FloatField(null=True, blank=True)
    radius_m = models.FloatField(default=default_radius_m)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='active', db_index=True)
    # 검색어 CLIP 텍스트 임베딩 (에지가 계산해서 보냄)
    query_emb = models.BinaryField(null=True, blank=True)
    query_emb_model = models.CharField(max_length=128, blank=True, default='')
    query_emb_dim = models.IntegerField(null=True, blank=True)
    emb_status = models.CharField(max_length=10, choices=EMB_STATUS_CHOICES, default='pending', db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at', '-id']

    def __str__(self):
        return f'#{self.pk} {self.title}'


class Candidate(models.Model):
    """수색 결과 후보 1명 (동일 인물로 묶인 목격 기록 묶음)"""
    case = models.ForeignKey(SearchCase, on_delete=models.CASCADE, related_name='candidates')
    rank = models.IntegerField()
    score = models.FloatField()
    attr_score = models.FloatField(default=0.0)
    emb_score = models.FloatField(default=0.0)
    matched_attrs = models.JSONField(default=dict)
    rep_sighting = models.ForeignKey(Sighting, null=True, blank=True,
                                     on_delete=models.SET_NULL, related_name='+')
    sightings = models.ManyToManyField(Sighting, through='CandidateSighting', related_name='candidates')
    confirmed = models.BooleanField(default=False)  # "이 사람 맞음"으로 고른 실종자 (수색은 그때 발견으로 끝남)
    generated_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['case', 'rank']

    def __str__(self):
        return f'case {self.case_id} #{self.rank}'


class CandidateSighting(models.Model):
    candidate = models.ForeignKey(Candidate, on_delete=models.CASCADE, related_name='links')
    sighting = models.ForeignKey(Sighting, on_delete=models.CASCADE, related_name='candidate_links')

    class Meta:
        unique_together = [('candidate', 'sighting')]


class CaseAlert(models.Model):
    """진행 중인 수색과 맞는 새 목격 기록 알림"""
    case = models.ForeignKey(SearchCase, on_delete=models.CASCADE, related_name='alerts')
    sighting = models.ForeignKey(Sighting, on_delete=models.CASCADE, related_name='alerts')
    score = models.FloatField()
    created_at = models.DateTimeField(auto_now_add=True)
    seen = models.BooleanField(default=False)

    class Meta:
        ordering = ['id']
        unique_together = [('case', 'sighting')]

    def __str__(self):
        return f'case {self.case_id} ← sighting {self.sighting_id}'
