"""목격 기록 Image blog 화면 (기존 blog 템플릿·스타일 재사용)"""
from datetime import datetime
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from .models import Camera, Sighting
from .permissions import SEARCHER, in_group, is_admin
from .vocab import FIELDS, field_ko, value_ko


def _check(user):
    # CCTV 이미지라 수색자·관리자만 볼 수 있음
    if not (is_admin(user) or in_group(user, SEARCHER)):
        raise PermissionDenied


def _local_dt(value):
    """<input type="datetime-local"> 값 → KST aware datetime"""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    return timezone.make_aware(dt, ZoneInfo(settings.TIME_ZONE)) if timezone.is_naive(dt) else dt


@login_required
def sighting_list(request):
    _check(request.user)
    qs = Sighting.objects.select_related('camera').order_by('-t_best', '-id')
    camera = request.GET.get('camera', '')
    t_from, t_to = request.GET.get('from', ''), request.GET.get('to', '')
    if camera:
        qs = qs.filter(camera__code=camera)
    if _local_dt(t_from):
        qs = qs.filter(t_best__gte=_local_dt(t_from))
    if _local_dt(t_to):
        qs = qs.filter(t_best__lte=_local_dt(t_to))
    page = Paginator(qs, 20).get_page(request.GET.get('page'))
    params = request.GET.copy()
    params.pop('page', None)
    return render(request, 'search/sighting_list.html', {
        'page_obj': page,
        'cameras': Camera.objects.all(),
        'camera': camera, 't_from': t_from, 't_to': t_to,
        'query': params.urlencode(),
    })


@login_required
def sighting_detail(request, pk):
    _check(request.user)
    s = get_object_or_404(Sighting.objects.select_related('camera'), pk=pk)
    attrs = [(field_ko(f), value_ko(f, (s.attributes or {}).get(f))) for f in FIELDS]
    return render(request, 'search/sighting_detail.html', {'s': s, 'attrs': attrs})
