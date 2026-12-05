"""search 앱 REST API (contracts §5.3)"""
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from PIL import Image
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import services
from .models import Camera, Candidate, CaseAlert, MapInfo, Place, SearchCase, Sighting
from .pagination import StandardPagination
from .permissions import IsAdmin, IsDevice, IsSearcher, is_admin, role_of
from .serializers import (CameraSerializer, CaseCreateSerializer, EmbeddingSerializer, PlaceSerializer,
                          SightingSerializer, SightingUploadSerializer, abs_url, alert_json, camera_json, case_json,
                          iso, route_json, sighting_json)
from .vocab import get_vocab


def parse_time_param(value, name):
    """?from=2026-12-05T14:00:00+09:00 ('+'가 공백으로 바뀌어 와도 처리, 시간대 없으면 KST)"""
    if not value:
        return None
    v = value.strip()
    try:
        dt = parse_datetime(v) or parse_datetime(v.replace(' ', '+'))
    except ValueError:  # 형식은 맞는데 없는 날짜 (13월 등)
        dt = None
    if dt is None:
        raise ValidationError({name: ['ISO 8601 시각이 아닙니다.']})
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, ZoneInfo(settings.TIME_ZONE))
    return dt


def my_cases(user):
    """수색은 만든 사람과 관리자만 (다른 수색자에게는 404)"""
    qs = SearchCase.objects.all()
    return qs if is_admin(user) else qs.filter(created_by=user)


def my_candidates(user):
    qs = Candidate.objects.select_related('case')
    return qs if is_admin(user) else qs.filter(case__created_by=user)


def require_active(case):
    """발견·종료된 수색은 읽기만 가능 (rerank·close·confirm·임베딩 제출은 400)"""
    if case.status != 'active':
        raise ValidationError({'detail': '이미 끝난 수색입니다 (발견·종료된 수색은 바꿀 수 없습니다).'})


# ---------------------------------------------------------------- 계정·어휘

class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({'username': request.user.username, 'role': role_of(request.user)})


class VocabView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return Response(get_vocab())


# ---------------------------------------------------------------- 카메라·장소·지도

class CameraListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response([camera_json(c) for c in Camera.objects.all()])


def _upsert(items, key, model, lookup, fields):
    created = updated = 0
    with transaction.atomic():
        for item in items:
            defaults = {f: item[f] for f in fields if f in item}
            _, new = model.objects.update_or_create(**{lookup: item[key]}, defaults=defaults)
            created += new
            updated += not new
    return {'created': created, 'updated': updated}


class CameraBulkView(APIView):
    """{"cameras": [Camera]} → id 기준 upsert"""
    permission_classes = [IsAdmin]

    def post(self, request):
        ser = CameraSerializer(data=request.data.get('cameras'), many=True)
        ser.is_valid(raise_exception=True)
        return Response(_upsert(ser.validated_data, 'id', Camera, 'code',
                                ['name', 'x', 'y', 'yaw_deg', 'fov_deg', 'active']))


class PlaceListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response([PlaceSerializer(p).data for p in Place.objects.all()])


class PlaceBulkView(APIView):
    """{"places": [...]} → name 기준 upsert"""
    permission_classes = [IsAdmin]

    def post(self, request):
        ser = PlaceSerializer(data=request.data.get('places'), many=True)
        ser.is_valid(raise_exception=True)
        return Response(_upsert(ser.validated_data, 'name', Place, 'name', ['x', 'y']))


def map_json(m, request):
    return {
        'image_url': abs_url(request, m.image),
        'origin_x': m.origin_x,
        'origin_y': m.origin_y,
        'px_per_m': m.px_per_m,
        'width_px': m.width_px,
        'height_px': m.height_px,
        'cameras': [camera_json(c) for c in Camera.objects.all()],
    }


class MapView(APIView):
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_permissions(self):
        return [IsAdmin()] if self.request.method == 'POST' else [IsAuthenticated()]

    def get(self, request):
        m = MapInfo.current()
        if m is None:
            return Response({'detail': '지도 정보가 없습니다.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(map_json(m, request))

    def post(self, request):
        image = request.FILES.get('image')
        errors = {}
        if image is None:
            errors['image'] = ['지도 이미지 파일이 필요합니다.']
        vals = {}
        for key in ('origin_x', 'origin_y', 'px_per_m'):
            try:
                vals[key] = float(request.data.get(key))
            except (TypeError, ValueError):
                errors[key] = ['숫자가 필요합니다.']
        if errors:
            return Response(errors, status=status.HTTP_400_BAD_REQUEST)
        try:
            with Image.open(image) as im:
                vals['width_px'], vals['height_px'] = im.size
            image.seek(0)
        except Exception:
            return Response({'image': ['이미지 파일이 아닙니다.']}, status=status.HTTP_400_BAD_REQUEST)
        old = list(MapInfo.objects.all())
        m = MapInfo.objects.create(image=image, **vals)
        for o in old:
            o.delete()  # 지도는 1개만 유지
        return Response(map_json(m, request))


# ---------------------------------------------------------------- 목격 기록

class SightingListView(generics.ListAPIView):
    """GET: 수색자 목록 (?camera=&edge_id=&from=&to=), POST: 에지 업로드"""
    pagination_class = StandardPagination
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_permissions(self):
        return [IsDevice()] if self.request.method == 'POST' else [IsSearcher()]

    def get_serializer_class(self):
        # 브라우저 API 화면의 POST 폼은 업로드 serializer로 그림 (출력용으로 그리면 500)
        return SightingUploadSerializer if self.request.method == 'POST' else SightingSerializer

    def get_queryset(self):
        qs = Sighting.objects.select_related('camera').order_by('t_best', 'id')
        p = self.request.query_params
        if p.get('camera'):
            qs = qs.filter(camera__code__in=[c.strip() for c in p['camera'].split(',') if c.strip()])
        if p.get('edge_id'):  # 평가 실행(edge-eval-S1)과 시연(edge-1) 기록 구분
            qs = qs.filter(edge_id=p['edge_id'])
        t_from = parse_time_param(p.get('from'), 'from')
        t_to = parse_time_param(p.get('to'), 'to')
        if t_from:
            qs = qs.filter(t_best__gte=t_from)
        if t_to:
            qs = qs.filter(t_best__lte=t_to)
        return qs

    def post(self, request):
        ser = SightingUploadSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        # 한 트랙 = 기록 1개: (edge_id, track_id)가 이미 있으면 새로 만들지 않고 갱신 (재전송도 여기서 걸러짐)
        track = Sighting.objects.filter(edge_id=d['edge_id'], track_id=d['track_id']).first()
        if track is None:
            try:
                with transaction.atomic():
                    s = ser.save(uploaded_by=request.user)
            except IntegrityError:  # 같은 트랙이 동시에 들어와 다른 요청이 먼저 저장함 → 그 기록을 갱신
                track = Sighting.objects.get(edge_id=d['edge_id'], track_id=d['track_id'])
        if track is not None:
            # 긴 트랙: 같은 track_id 재전송 → 기존 기록 갱신 (id 유지)
            services.upsert_track(track, d)
            services.check_alerts(track)  # 같은 (수색, 기록) 알림은 get_or_create로 한 번만
            return Response(sighting_json(track, request), status=status.HTTP_200_OK)
        services.check_alerts(s)
        return Response(sighting_json(s, request), status=status.HTTP_201_CREATED)


class SightingDetailView(APIView):
    permission_classes = [IsSearcher]

    def get(self, request, pk):
        s = get_object_or_404(Sighting.objects.select_related('camera'), pk=pk)
        return Response(sighting_json(s, request))


class SightingImageView(APIView):
    """크롭/전체 프레임 jpg — CCTV 이미지는 공개 /media/ 대신 인증된 이 뷰로만 제공"""
    permission_classes = [IsSearcher]
    field = 'image'  # 'image' 또는 'frame_image'

    def perform_content_negotiation(self, request, force=False):
        # <img> 요청의 Accept(image/*)로 406이 나지 않게 (에러 응답은 JSON)
        return super().perform_content_negotiation(request, force=True)

    def get(self, request, pk):
        s = get_object_or_404(Sighting, pk=pk)
        f = getattr(s, self.field)
        if not f or not f.storage.exists(f.name):
            raise Http404
        return FileResponse(f.open('rb'), content_type='image/jpeg')


# ---------------------------------------------------------------- 수색

class CaseListView(generics.ListAPIView):
    permission_classes = [IsSearcher]
    pagination_class = StandardPagination
    serializer_class = CaseCreateSerializer  # 브라우저 API 화면의 POST 폼용 (목록 출력은 case_json)

    def get_queryset(self):
        qs = my_cases(self.request.user).order_by('-created_at', '-id')
        st = self.request.query_params.get('status')
        if st:
            qs = qs.filter(status__in=st.split(','))
        return qs

    def list(self, request, *args, **kwargs):
        page = self.paginate_queryset(self.get_queryset())
        return self.get_paginated_response([case_json(c, request) for c in page])

    def post(self, request):
        ser = CaseCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        case = ser.save(created_by=request.user)
        return Response(case_json(case, request, with_candidates=True), status=status.HTTP_201_CREATED)


class CaseDetailView(APIView):
    permission_classes = [IsSearcher]

    def get(self, request, pk):
        case = get_object_or_404(my_cases(request.user), pk=pk)
        return Response(case_json(case, request, with_candidates=True))


class CaseRerankView(APIView):
    """그 사이 새로 들어온 목격까지 넣어 다시 랭킹 (검색어 임베딩이 있어야 함)"""
    permission_classes = [IsSearcher]

    def post(self, request, pk):
        case = get_object_or_404(my_cases(request.user), pk=pk)
        require_active(case)
        if not case.query_emb:
            return Response({'detail': '검색어 임베딩이 아직 없습니다. 에지가 켜져 있어야 검색 결과가 나옵니다.'},
                            status=status.HTTP_400_BAD_REQUEST)
        services.rank_case(case)
        return Response(case_json(case, request, with_candidates=True))


class CaseCloseView(APIView):
    """찾지 못하고 수색 종료 → closed (발견은 "이 사람 맞음"으로만). 요청 본문은 보지 않음"""
    permission_classes = [IsSearcher]

    def post(self, request, pk):
        case = get_object_or_404(my_cases(request.user), pk=pk)
        require_active(case)
        services.end_case(case, 'closed')
        return Response(case_json(case, request, with_candidates=True))


# ---------------------------------------------------------------- 검색어 임베딩 작업 (에지)

class SearchJobListView(APIView):
    permission_classes = [IsDevice]

    def get(self, request):
        st = request.query_params.get('status', 'pending')
        qs = SearchCase.objects.filter(status='active').order_by('created_at', 'id')
        if st != 'all':
            qs = qs.filter(emb_status=st)
        return Response([{'id': c.pk, 'query_text_en': c.query_text_en, 'created_at': iso(c.created_at)}
                         for c in qs])


class SearchJobEmbeddingView(APIView):
    permission_classes = [IsDevice]

    def post(self, request, pk):
        case = get_object_or_404(SearchCase, pk=pk)
        require_active(case)
        ser = EmbeddingSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        n = services.set_query_embedding(case, d['emb'], d['emb_model'], d['emb_dim'])
        return Response({'emb_status': case.emb_status, 'num_candidates': n})


# ---------------------------------------------------------------- 후보·동선·이 사람 맞음

class CandidateRouteView(APIView):
    permission_classes = [IsSearcher]

    def get(self, request, pk):
        cand = get_object_or_404(my_candidates(request.user), pk=pk)
        return Response(route_json(cand, services.route_links(cand), request))


class CandidateConfirmView(APIView):
    """이 사람 맞음 = 이 후보를 실종자로 표시하고 수색을 발견(found)으로 끝냄 → Case"""
    permission_classes = [IsSearcher]

    def post(self, request, pk):
        cand = get_object_or_404(my_candidates(request.user), pk=pk)
        require_active(cand.case)
        services.confirm_candidate(cand)
        return Response(case_json(cand.case, request, with_candidates=True))


# ---------------------------------------------------------------- 알림

def my_alerts(user):
    qs = CaseAlert.objects.filter(case__status='active').select_related('case', 'sighting__camera')
    return qs if is_admin(user) else qs.filter(case__created_by=user)


class AlertListView(APIView):
    """진행 중인 내 수색 전체의 알림 (?since_id=)"""
    permission_classes = [IsSearcher]
    LIMIT = 500

    def get(self, request):
        qs = my_alerts(request.user)
        since = request.query_params.get('since_id')
        if since not in (None, ''):
            try:
                qs = qs.filter(id__gt=int(since))
            except ValueError:
                return Response({'since_id': ['정수가 필요합니다.']}, status=status.HTTP_400_BAD_REQUEST)
        # 너무 많으면 최근 LIMIT개만 (id 오름차순 유지)
        alerts = list(qs.order_by('-id')[:self.LIMIT])[::-1]
        return Response([alert_json(a, request) for a in alerts])


class AlertSeenView(APIView):
    permission_classes = [IsSearcher]

    def post(self, request, pk):
        alert = get_object_or_404(my_alerts(request.user), pk=pk)
        alert.seen = True
        alert.save(update_fields=['seen'])
        return Response(alert_json(alert, request))
