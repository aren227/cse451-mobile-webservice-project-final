"""평가 공용 유틸: 시각, 어휘, IoU, 편집거리."""
import json
from datetime import datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
VOCAB_PATH = REPO / "common" / "attributes.json"
ATTR_FIELDS = ["gender", "age_group", "top_type", "top_color", "bottom_type", "bottom_color", "hat", "bag", "carry"]
COLOR_FIELDS = ["top_color", "bottom_color"]


def parse_iso(s):
    if s is None:
        return None
    return datetime.fromisoformat(str(s).replace("Z", "+00:00"))


def iso_ms(dt):
    return dt.isoformat(timespec="milliseconds")


def frame_time(start, f, fps):
    return start + timedelta(seconds=f / fps)


_VOCAB_CACHE = {}


def load_vocab(path=VOCAB_PATH):
    path = Path(path)
    if path not in _VOCAB_CACHE:
        with open(path, encoding="utf-8") as f:
            _VOCAB_CACHE[path] = json.load(f)
    return _VOCAB_CACHE[path]


def field_values(vocab, field):
    """필드의 허용 값 목록 (색 필드는 팔레트)."""
    spec = vocab["fields"][field]
    if spec.get("palette"):
        return list(vocab[spec["palette"]].keys())
    return list(spec["values"].keys())


def similarity(vocab, field, a, b):
    """attributes.json similarity 표 기준 부분 점수 (서버 점수와 같은 규칙)."""
    if a == b:
        return 1.0
    if b in (None, "") or a in (None, ""):
        return 0.0
    if b == vocab.get("unknown_value", "unknown"):
        return vocab["similarity"]["unknown_score"]
    key = "colors" if field in COLOR_FIELDS else field
    for x, y, s in vocab["similarity"].get(key, []):
        if {x, y} == {a, b}:
            return float(s)
    return 0.0


def iou(a, b):
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    iw = max(0.0, min(ax2, bx2) - max(ax1, bx1))
    ih = max(0.0, min(ay2, by2) - max(ay1, by1))
    inter = iw * ih
    if inter <= 0:
        return 0.0
    ua = (ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - inter
    return inter / ua if ua > 0 else 0.0


def edit_distance(a, b):
    """레벤슈타인 거리 (리스트)."""
    a, b = list(a), list(b)
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, y in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y))
        prev = cur
    return prev[-1]


def collapse(seq):
    """연속 중복 제거: [a,a,b,a] → [a,b,a]."""
    out = []
    for x in seq:
        if not out or out[-1] != x:
            out.append(x)
    return out


def norm_edit_distance(a, b):
    """정규화 편집거리 = lev / max(len) (둘 다 비면 0)."""
    n = max(len(a), len(b))
    return 0.0 if n == 0 else edit_distance(a, b) / n


def sighting_cam(s):
    c = s.get("camera")
    if isinstance(c, dict):
        return c.get("id")
    return c or s.get("camera_id")


def save_json(obj, path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, default=str)
