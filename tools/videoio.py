"""tools 공용: ffmpeg 파이프 H.264 쓰기 + 시각 포맷."""
import shutil
import subprocess
from datetime import datetime, timedelta


def find_ffmpeg(name="ffmpeg"):
    p = shutil.which(name) or f"/opt/homebrew/bin/{name}"
    return p


class FFmpegWriter:
    """BGR 프레임을 받아 H.264(yuv420p, 고정 fps) mp4로 저장."""

    def __init__(self, path, width, height, fps, crf=23, preset="veryfast", gop=None):
        self.size = (width, height)
        cmd = [
            find_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
            "-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p",
            "-g", str(gop or int(2 * fps)), "-bf", "0", "-movflags", "+faststart", str(path),
        ]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    def write(self, frame):
        h, w = frame.shape[:2]
        if (w, h) != self.size:
            raise ValueError(f"frame size {w}x{h} != {self.size}")
        self.proc.stdin.write(frame.tobytes())

    def close(self):
        self.proc.stdin.close()
        rc = self.proc.wait()
        if rc != 0:
            raise RuntimeError(f"ffmpeg exited with {rc}")


def parse_iso(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def iso_ms(dt):
    """ISO 8601 + 밀리초 + 오프셋 (예: 2026-12-05T14:00:08.000+09:00)."""
    return dt.isoformat(timespec="milliseconds")


def frame_time(start, f, fps):
    return start + timedelta(seconds=f / fps)
