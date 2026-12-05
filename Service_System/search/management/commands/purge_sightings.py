from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from search.models import Candidate, SearchCase, Sighting


class Command(BaseCommand):
    help = '보존기간이 지난 목격 기록·종료된 수색 삭제 (PythonAnywhere 예약 작업으로 매일 실행)'

    def add_arguments(self, parser):
        parser.add_argument('--days', type=int, default=7, help='목격 기록 보존 일수 (기본 7)')
        parser.add_argument('--case-days', type=int, default=30, help='종료된 수색 보존 일수 (기본 30)')
        parser.add_argument('--dry-run', action='store_true', help='지우지 않고 개수만 출력')

    def handle(self, *args, **opts):
        now = timezone.now()
        # 1) 종료(발견·종료)된 지 case-days가 지난 수색 → 후보·알림까지 같이 삭제
        old_cases = SearchCase.objects.exclude(status='active').filter(
            closed_at__lt=now - timedelta(days=opts['case_days']))
        n_cases = old_cases.count()

        # 2) 진행 중인 수색의 후보·알림에 연결된 기록은 남기고 나머지 오래된 기록 삭제
        keep = Q(candidate_links__candidate__case__status='active') | Q(alerts__case__status='active')
        keep_ids = set(Sighting.objects.filter(keep).values_list('id', flat=True))
        keep_ids |= set(Candidate.objects.filter(case__status='active', rep_sighting__isnull=False)
                        .values_list('rep_sighting_id', flat=True))
        old = Sighting.objects.filter(created_at__lt=now - timedelta(days=opts['days'])).exclude(id__in=keep_ids)

        if opts['dry_run']:
            self.stdout.write(f'[dry-run] 목격 기록 {old.count()}건, 수색 {n_cases}건 삭제 예정')
            return
        old_cases.delete()
        n_sightings = old.count()
        old.delete()  # post_delete 시그널로 크롭·프레임 파일도 삭제
        self.stdout.write(f'삭제: 목격 기록 {n_sightings}건, 수색 {n_cases}건 (보존 {len(keep_ids)}건 제외)')
