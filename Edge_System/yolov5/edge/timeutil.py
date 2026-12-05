"""시각 처리 (contracts §1, §7): 모든 시각은 KST(+09:00) ISO 8601."""
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9), "KST")


def now_kst():
    return datetime.now(KST)


def parse_iso(s):
    t = datetime.fromisoformat(s)
    return t if t.tzinfo else t.replace(tzinfo=KST)


def iso_ms(t):
    """밀리초까지: 2026-12-05T14:03:12.400+09:00"""
    return t.astimezone(KST).isoformat(timespec="milliseconds")


def iso_s(t):
    """초까지 (지표용): 2026-12-05T14:03:20+09:00"""
    return t.astimezone(KST).isoformat(timespec="seconds")


def file_time(start_time, frame_idx, fps):
    """파일 모드 목격 시각 = start_time + frame_idx / fps"""
    return start_time + timedelta(seconds=frame_idx / fps)
