from django.apps import AppConfig


class SearchConfig(AppConfig):
    name = 'search'
    verbose_name = '실종자 수색'

    def ready(self):
        # 목격 기록 삭제 시 이미지 파일도 같이 지우는 시그널 등록
        from . import signals  # noqa: F401
