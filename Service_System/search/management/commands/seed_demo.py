import os

from django.contrib.auth.models import Group, User
from django.core.management.base import BaseCommand, CommandError
from rest_framework.authtoken.models import Token

from search.permissions import DEVICE, SEARCHER

DEMO_USERS = [
    # (아이디, 그룹, 관리자 여부)
    ('admin', None, True),
    ('edge1', DEVICE, False),
    ('searcher1', SEARCHER, False),
]


class Command(BaseCommand):
    help = '계정 생성: admin / edge1(device) / searcher1(searcher), 비밀번호는 환경변수 DEMO_PASSWORD (필수)'

    def handle(self, *args, **opts):
        # 비밀번호는 레포에 두지 않음 (기본값 없음)
        password = os.environ.get('DEMO_PASSWORD')
        if not password:
            raise CommandError('DEMO_PASSWORD 환경변수가 필요합니다. 예: DEMO_PASSWORD=... python manage.py seed_demo')
        groups = {name: Group.objects.get_or_create(name=name)[0] for name in (DEVICE, SEARCHER)}
        for username, group, staff in DEMO_USERS:
            user, created = User.objects.get_or_create(username=username)
            user.is_staff = user.is_superuser = staff
            user.set_password(password)  # 다시 실행하면 비밀번호도 맞춰 줌
            user.save()
            if group:
                user.groups.add(groups[group])
            token, _ = Token.objects.get_or_create(user=user)
            role = 'admin' if staff else group
            self.stdout.write(f'{username:<10} role={role:<8} token={token.key}'
                              f'{"  (created)" if created else ""}')
