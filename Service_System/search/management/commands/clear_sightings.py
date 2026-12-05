from django.core.management.base import BaseCommand

from search.models import Candidate, SearchCase, Sighting


class Command(BaseCommand):
    help = '평가 실행 사이 초기화: 목격 기록(이미지 파일 포함) 삭제, --with-cases면 수색 사건·후보·알림도 삭제'

    def add_arguments(self, parser):
        parser.add_argument('--edge-id', help='이 edge_id의 기록만 삭제 (예: edge-eval-S1)')
        parser.add_argument('--with-cases', action='store_true', help='수색 사건·후보·알림까지 모두 삭제')

    def handle(self, *args, **opts):
        n_cases = 0
        if opts['with_cases']:
            n_cases = SearchCase.objects.count()
            SearchCase.objects.all().delete()  # 후보·알림은 CASCADE
        qs = Sighting.objects.all()
        if opts['edge_id']:
            qs = qs.filter(edge_id=opts['edge_id'])
        n = qs.count()
        qs.delete()  # post_delete 시그널로 크롭·프레임 파일도 삭제
        # 기록이 다 지워져 빈 후보는 정리
        Candidate.objects.filter(links__isnull=True).delete()
        target = f"edge_id={opts['edge_id']}" if opts['edge_id'] else '전체'
        self.stdout.write(f'삭제: 목격 기록 {n}건 ({target}), 수색 {n_cases}건')
