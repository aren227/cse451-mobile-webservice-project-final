import json
from zoneinfo import ZoneInfo

from django.conf import settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import serializers

from .embeddings import decode_b64
from .models import Camera, Candidate, SearchCase, Sighting
from .vocab import FIELDS, build_sentence, field_values, unknown_value


# ---------------------------------------------------------------- 공통 필드

def iso(value):
    """KST + 밀리초 ISO 8601 (2026-12-05T14:03:12.400+09:00)"""
    if value is None:
        return None
    return timezone.localtime(value, ZoneInfo(settings.TIME_ZONE)).isoformat(timespec='milliseconds')


class JSONStringField(serializers.Field):
    """multipart에서는 JSON 문자열, JSON 요청에서는 객체 그대로 받음"""

    def to_internal_value(self, data):
        if isinstance(data, str):
            try:
                return json.loads(data)
            except ValueError:
                raise serializers.ValidationError('JSON 문자열이 아닙니다.')
        return data

    def to_representation(self, value):
        return value


def abs_url(request, f):
    if not f or not f.name:
        return None
    url = f.url
    return request.build_absolute_uri(url) if request else url


def sighting_image_url(request, s, name):
    """CCTV 이미지는 인증된 뷰 주소 (/api/sightings/{id}/image/, /frame/)"""
    url = reverse(name, args=[s.pk])
    return request.build_absolute_uri(url) if request else url


def camera_json(cam, short=False):
    d = {'id': cam.code, 'name': cam.name, 'x': cam.x, 'y': cam.y}
    if not short:
        d.update({'yaw_deg': cam.yaw_deg, 'fov_deg': cam.fov_deg, 'active': cam.active})
    return d


# ---------------------------------------------------------------- 카메라·장소

class CameraSerializer(serializers.Serializer):
    """Camera 입출력 (id = code)"""
    id = serializers.CharField(max_length=32)
    name = serializers.CharField(max_length=100)
    x = serializers.FloatField()
    y = serializers.FloatField()
    yaw_deg = serializers.FloatField(required=False, default=0.0)
    fov_deg = serializers.FloatField(required=False)  # 없으면 모델 기본값(새 카메라) 또는 기존 값 유지
    active = serializers.BooleanField(required=False, default=True)

    def to_representation(self, cam):
        return camera_json(cam)


class PlaceSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    x = serializers.FloatField()
    y = serializers.FloatField()

    def to_representation(self, p):
        return {'name': p.name, 'x': p.x, 'y': p.y}


# ---------------------------------------------------------------- 목격 기록

def sighting_json(s, request):
    return {
        'id': s.pk,
        'camera': camera_json(s.camera, short=True),
        'edge_id': s.edge_id,
        'track_id': s.track_id,
        't_start': iso(s.t_start),
        't_end': iso(s.t_end),
        't_best': iso(s.t_best),
        'frame_idx': s.frame_idx,
        'bbox': s.bbox,
        'attributes': s.attributes,
        'description_ko': s.description_ko,
        'sentence_en': s.sentence_en,
        'yolo_items': s.yolo_items,
        'quality': s.quality,
        'image_url': sighting_image_url(request, s, 'sighting-image'),
        'frame_image_url': sighting_image_url(request, s, 'sighting-frame'),
        'created_at': iso(s.created_at),
    }


class SightingSerializer(serializers.BaseSerializer):
    """응답용 (임베딩 제외)"""

    def to_representation(self, s):
        return sighting_json(s, self.context.get('request'))


YOLO_ITEMS = {'backpack', 'handbag', 'umbrella', 'suitcase'}


class SightingUploadSerializer(serializers.Serializer):
    """POST /api/sightings/ (multipart, contracts §5.4). 모르는 필드(옛 에지의 client_uid, emb_text)는 무시"""
    camera_id = serializers.CharField(max_length=32)
    edge_id = serializers.CharField(max_length=64)
    track_id = serializers.CharField(max_length=128)
    t_start = serializers.DateTimeField()
    t_end = serializers.DateTimeField()
    t_best = serializers.DateTimeField()
    frame_idx = serializers.IntegerField(required=False, allow_null=True)
    frame_w = serializers.IntegerField(min_value=1)
    frame_h = serializers.IntegerField(min_value=1)
    bbox = JSONStringField()
    attributes = JSONStringField()
    description_ko = serializers.CharField(required=False, allow_blank=True, default='')
    sentence_en = serializers.CharField()
    yolo_items = JSONStringField(required=False, default=list)
    quality = serializers.FloatField(required=False, allow_null=True)
    emb_image = serializers.CharField(trim_whitespace=True)
    emb_model = serializers.CharField(max_length=128)
    emb_dim = serializers.IntegerField(min_value=1)
    image = serializers.ImageField()
    frame_image = serializers.ImageField()

    def validate_camera_id(self, value):
        cam = Camera.objects.filter(code=value).first()
        if cam is None:
            raise serializers.ValidationError(f'등록되지 않은 카메라입니다: {value}')
        return cam

    def validate_bbox(self, value):
        if not (isinstance(value, list) and len(value) == 4
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value)):
            raise serializers.ValidationError('[x1, y1, x2, y2] 숫자 4개여야 합니다.')
        return [int(round(v)) for v in value]

    def validate_attributes(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError('속성 객체(JSON)여야 합니다.')
        unknown = unknown_value()
        out, errors = {}, []
        for f in FIELDS:
            v = value.get(f)
            if v in (None, ''):
                v = unknown  # 빠진 필드는 unknown
            if v != unknown and v not in field_values(f):
                errors.append(f'{f}: "{v}"는 어휘에 없는 값입니다.')
            out[f] = v
        if errors:
            raise serializers.ValidationError(errors)
        return out

    def validate_yolo_items(self, value):
        if value in (None, ''):
            return []
        if not (isinstance(value, list) and all(isinstance(v, str) for v in value)):
            raise serializers.ValidationError('문자열 배열이어야 합니다.')
        return [v for v in value if v in YOLO_ITEMS]

    def validate(self, data):
        try:
            data['emb_image'] = decode_b64(data['emb_image'], data['emb_dim'])
        except ValueError as e:
            raise serializers.ValidationError({'emb_image': [str(e)]})
        return data

    def create(self, data):
        data = dict(data)
        data['camera'] = data.pop('camera_id')
        return Sighting.objects.create(**data)


# ---------------------------------------------------------------- 수색

def normalize_query_attrs(value):
    """검색어 속성 → 9개 필드 (미지정·unknown은 null). 어휘에 없는 값은 에러"""
    if value in (None, ''):
        value = {}
    if not isinstance(value, dict):
        raise serializers.ValidationError('속성 객체(JSON)여야 합니다.')
    extra = set(value) - set(FIELDS)
    if extra:
        raise serializers.ValidationError(f'알 수 없는 필드: {", ".join(sorted(extra))}')
    unknown = unknown_value()
    out, errors = {}, []
    for f in FIELDS:
        v = value.get(f)
        if v in ('', unknown):
            v = None
        if v is not None and v not in field_values(f):
            errors.append(f'{f}: "{v}"는 어휘에 없는 값입니다.')
        out[f] = v
    if errors:
        raise serializers.ValidationError(errors)
    return out


class CaseCreateSerializer(serializers.Serializer):
    """POST /api/cases/ (앱 수색 폼)"""
    title = serializers.CharField(max_length=200, required=False, allow_blank=True, default='')
    query_attrs = JSONStringField()
    missing_time = serializers.DateTimeField(required=False, allow_null=True, default=None)
    last_x = serializers.FloatField(required=False, allow_null=True, default=None)
    last_y = serializers.FloatField(required=False, allow_null=True, default=None)
    radius_m = serializers.FloatField(required=False, min_value=0)  # 없으면 모델 기본값 DEFAULT_RADIUS_M

    def validate_query_attrs(self, value):
        return normalize_query_attrs(value)

    def validate(self, data):
        if (data.get('last_x') is None) != (data.get('last_y') is None):
            raise serializers.ValidationError({'last_x': ['last_x, last_y는 같이 보내야 합니다.']})
        return data

    def create(self, data):
        data = dict(data)
        if not data.get('title'):
            data['title'] = '실종자 수색'
        data['query_text_en'] = build_sentence(data['query_attrs'])
        return SearchCase.objects.create(**data)


def candidate_json(cand, request, links=None):
    links = links if links is not None else list(cand.links.all())
    sightings = [l.sighting for l in links]
    last = max(sightings, key=lambda s: (s.t_best, s.pk)) if sightings else None
    return {
        'id': cand.pk,
        'case_id': cand.case_id,
        'rank': cand.rank,
        'score': cand.score,
        'attr_score': cand.attr_score,
        'emb_score': cand.emb_score,
        'matched_attrs': cand.matched_attrs,
        'num_sightings': len(sightings),
        'rep_sighting': sighting_json(cand.rep_sighting, request) if cand.rep_sighting else None,
        'last_sighting': sighting_json(last, request) if last else None,
        'confirmed': cand.confirmed,
    }


def case_json(case, request, with_candidates=False):
    d = {
        'id': case.pk,
        'title': case.title,
        'status': case.status,
        'emb_status': case.emb_status,
        'query_attrs': {f: (case.query_attrs or {}).get(f) for f in FIELDS},
        'query_text_en': case.query_text_en,
        'missing_time': iso(case.missing_time),
        'last_x': case.last_x,
        'last_y': case.last_y,
        'radius_m': case.radius_m,
        'created_at': iso(case.created_at),
        'closed_at': iso(case.closed_at),
    }
    if with_candidates:
        cands = (Candidate.objects.filter(case=case).order_by('rank')
                 .select_related('rep_sighting__camera')
                 .prefetch_related('links__sighting__camera'))
        d['candidates'] = [candidate_json(c, request) for c in cands]
    return d


def route_json(cand, links, request):
    return {
        'candidate_id': cand.pk,
        'case_id': cand.case_id,
        'points': [{
            't': iso(l.sighting.t_best),
            'camera_id': l.sighting.camera.code,
            'x': l.sighting.camera.x,
            'y': l.sighting.camera.y,
            'sighting': sighting_json(l.sighting, request),
        } for l in links],
    }


def alert_json(alert, request):
    return {
        'id': alert.pk,
        'case_id': alert.case_id,
        'case_title': alert.case.title,
        'score': alert.score,
        'sighting': sighting_json(alert.sighting, request),
        'created_at': iso(alert.created_at),
        'seen': alert.seen,
    }


class EmbeddingSerializer(serializers.Serializer):
    """POST /api/search-jobs/{id}/embedding/"""
    emb = serializers.CharField()
    emb_model = serializers.CharField(max_length=128)
    emb_dim = serializers.IntegerField(min_value=1, required=False, default=512)

    def validate(self, data):
        try:
            data['emb'] = decode_b64(data['emb'], data['emb_dim'])
        except ValueError as e:
            raise serializers.ValidationError({'emb': [str(e)]})
        return data
