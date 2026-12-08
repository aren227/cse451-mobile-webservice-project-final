"""인상착의 어휘 로드 (common/attributes.json + common/sentence.py 를 직접 사용)."""
import importlib.util
from pathlib import Path

EDGE_DIR = Path(__file__).resolve().parent
YOLO_DIR = EDGE_DIR.parent  # YOLOv5 레포 폴더 (detect.py, models/ 가 있는 곳)


def find_common(start=EDGE_DIR):
    """위 폴더로 올라가며 common/attributes.json 을 찾음 (폴더 이름·깊이가 바뀌어도 동작)"""
    for d in [Path(start), *Path(start).parents]:
        if (d / "common" / "attributes.json").exists():
            return d / "common"
    raise FileNotFoundError(f"common/attributes.json 을 찾을 수 없음 ({start} 의 상위 폴더들)")


COMMON_DIR = find_common()

FIELDS = ["gender", "age_group", "top_type", "top_color", "bottom_type", "bottom_color", "hat", "bag", "carry"]
YOLO_ITEMS = {24: "backpack", 25: "umbrella", 26: "handbag", 28: "suitcase"}  # COCO 클래스 번호 → 이름

# common/sentence.py 를 모듈로 불러옴 (서버와 같은 함수 결과를 내기 위해 복사하지 않고 직접 사용)
_spec = importlib.util.spec_from_file_location("common_sentence", COMMON_DIR / "sentence.py")
_sentence = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_sentence)

VOCAB = _sentence.load_vocab(COMMON_DIR / "attributes.json")
UNKNOWN = VOCAB["unknown_value"]
COLOR_FIELDS = ("top_color", "bottom_color")
MERGED_COLORS = VOCAB.get("merged_colors", {})  # 어휘에서 뺀 색 → 대신 쓰는 색 (예: navy·brown → black)
MERGED_VALUES = VOCAB.get("merged_values", {})  # 색이 아닌 필드의 뺀 값 → 대신 쓰는 값 (예: bottom_type jeans → pants)


def field_values(field):
    """필드의 허용 값 목록 (unknown 제외)."""
    spec = VOCAB["fields"][field]
    if spec.get("palette") == "colors":
        return list(VOCAB["colors"].keys())
    return list(spec["values"].keys())


def build_sentence(attrs):
    """속성 → 영어 정규 문장 (common/sentence.py 그대로)."""
    return _sentence.build_sentence(attrs, VOCAB)


def merge_value(field, v):
    """어휘에서 뺀 값을 대신 쓰는 값으로: 색은 merged_colors(navy → black), 그 밖은 merged_values(jeans → pants)."""
    if not isinstance(v, str):
        return v
    if field in COLOR_FIELDS:
        v = MERGED_COLORS.get(v, v)
    return MERGED_VALUES.get(field, {}).get(v, v)


def sanitize(attrs):
    """VLM 출력 정리: 9개 필드만, 합친 값(색·청바지)은 대신 쓰는 값으로, 그래도 어휘에 없는 값은 unknown."""
    out = {}
    for f in FIELDS:
        v = merge_value(f, attrs.get(f) if isinstance(attrs, dict) else None)
        out[f] = v if v in field_values(f) else UNKNOWN
    return out


def json_schema():
    """Ollama 구조화 출력용 JSON 스키마 (어휘 enum + unknown)."""
    props = {f: {"type": "string", "enum": field_values(f) + [UNKNOWN]} for f in FIELDS}
    return {"type": "object", "properties": props, "required": list(FIELDS)}


def _ko(field, v):
    if field in ("top_color", "bottom_color"):
        return VOCAB["colors"][v]["ko"]
    return VOCAB["fields"][field]["values"][v]["ko"]


def describe_ko(attrs):
    """속성 → 한 줄 한국어 설명 (템플릿). 예: 회색 패딩, 검정 긴바지 차림의 노년(60대+) 남성 (지팡이)"""
    a = {f: attrs.get(f) for f in FIELDS if attrs.get(f) not in (None, "", UNKNOWN)}
    wear = []
    for tk, ck, default in (("top_type", "top_color", "상의"), ("bottom_type", "bottom_color", "하의")):
        if tk in a or ck in a:
            wear.append(" ".join(([_ko(ck, a[ck])] if ck in a else []) + [_ko(tk, a[tk]) if tk in a else default]))
    subject = " ".join(_ko(f, a[f]) for f in ("age_group", "gender") if f in a) or "사람"
    items = [_ko(f, a[f]) for f in ("hat", "bag", "carry") if a.get(f, "none") != "none"]
    s = (", ".join(wear) + " 차림의 " if wear else "") + subject
    return s + (f" ({', '.join(items)})" if items else "")
