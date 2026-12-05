from rest_framework.permissions import BasePermission

DEVICE = 'device'
SEARCHER = 'searcher'


def is_admin(user):
    return bool(user and user.is_authenticated and (user.is_staff or user.is_superuser))


def in_group(user, name):
    if not (user and user.is_authenticated):
        return False
    # 한 요청 안에서 그룹 조회를 반복하지 않도록 캐시
    cache = getattr(user, '_group_names', None)
    if cache is None:
        cache = set(user.groups.values_list('name', flat=True))
        user._group_names = cache
    return name in cache


def role_of(user):
    """device / searcher / admin, 역할이 없으면 None"""
    if is_admin(user):
        return 'admin'
    if in_group(user, DEVICE):
        return 'device'
    if in_group(user, SEARCHER):
        return 'searcher'
    return None


class IsAdmin(BasePermission):
    message = '관리자만 사용할 수 있습니다.'

    def has_permission(self, request, view):
        return is_admin(request.user)


class IsDevice(BasePermission):
    """에지 장치(device 그룹) 또는 관리자"""
    message = '에지 장치(device) 계정만 사용할 수 있습니다.'

    def has_permission(self, request, view):
        return is_admin(request.user) or in_group(request.user, DEVICE)


class IsSearcher(BasePermission):
    """수색자(searcher 그룹) 또는 관리자"""
    message = '수색자(searcher) 계정만 사용할 수 있습니다.'

    def has_permission(self, request, view):
        return is_admin(request.user) or in_group(request.user, SEARCHER)
