"""VLM 속성 추출: OllamaVLM(로컬 Ollama) / NullVLM(VLM 없이). 둘 다 extract(크롭) → 속성 9개, check()."""
import base64
import json
import logging

import cv2
import requests

from .vocab import FIELDS, MERGED_COLORS, MERGED_VALUES, UNKNOWN, VOCAB, field_values, json_schema, sanitize

log = logging.getLogger("edge.vlm")


def _color_line():
    """색 목록은 attributes.json 어휘 그대로 + 뺀 색은 어떤 색으로 답할지 (예: for navy, brown answer black)"""
    by_target = {}
    for src, dst in MERGED_COLORS.items():
        by_target.setdefault(dst, []).append(src)
    hints = "".join(f"; for {', '.join(srcs)} answer {dst}" for dst, srcs in by_target.items())
    return f"Colors: {' '.join(VOCAB['colors'])}{hints}."


def _bottom_line():
    """하의 종류 목록 + 뺀 값은 어떤 값으로 답할지 (예: for jeans answer pants)"""
    hints = "".join(f"; for {src} answer {dst}" for src, dst in MERGED_VALUES.get("bottom_type", {}).items())
    return f"bottom_type: {'|'.join(field_values('bottom_type'))}{hints}."


# 지시문은 system 메시지로 → 매 호출 같은 앞부분이라 Ollama가 캐시함 (이미지 토큰만 새로 계산)
PROMPT = f"""Extract appearance attributes of the ONE pedestrian in the CCTV crop. Use only allowed values; "unknown" if not visible.
gender: male|female. age_group: child(0-12)|young(13-39)|middle(40-59)|senior(60+).
top_type (outermost): tshirt|shirt|hoodie|jacket(windbreaker,suit jacket)|padding(puffer)|coat|cardigan.
{_bottom_line()} hat: none|cap|beanie|hat(brimmed,bucket).
bag: none|backpack|handbag|shoulder(crossbody)|suitcase. carry: none|cane|umbrella.
{_color_line()}
Reply with compact one-line JSON."""


class NullVLM:
    """VLM 없이 실행 (모든 필드 unknown) — 테스트·VLM 꺼짐용. OllamaVLM과 같은 메서드(extract, check)."""

    name = "none"

    def extract(self, crop_bgr):
        return {f: UNKNOWN for f in FIELDS}

    def check(self):
        pass


class OllamaVLM:
    """Ollama 로컬 VLM + 구조화 출력(JSON 스키마 enum 강제), temperature 0"""

    def __init__(self, model="qwen3-vl:4b-instruct", host="http://127.0.0.1:11434", timeout=60.0,
                 keep_alive="30m", num_predict=200):
        self.model = model
        self.name = f"ollama:{model}"
        self.host = host.rstrip("/")
        self.timeout = timeout
        self.keep_alive = keep_alive
        self.num_predict = num_predict
        self.session = requests.Session()

    def extract(self, crop_bgr):
        """사람 크롭(BGR) → 속성 9개 (어휘 값 또는 unknown)"""
        ok, buf = cv2.imencode(".jpg", crop_bgr, [cv2.IMWRITE_JPEG_QUALITY, 92])
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": PROMPT},
                         {"role": "user", "content": "Person crop:", "images": [base64.b64encode(buf.tobytes()).decode()]}],
            "format": json_schema(),
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {"temperature": 0, "num_predict": self.num_predict},
        }
        r = self.session.post(f"{self.host}/api/chat", json=payload, timeout=self.timeout)
        r.raise_for_status()
        body = r.json()
        try:
            out = json.loads(body["message"]["content"])
        except (KeyError, json.JSONDecodeError):
            log.warning("VLM 출력 파싱 실패: %.200s", body.get("message", {}).get("content"))
            out = {}
        return sanitize(out)

    def check(self):
        """Ollama 서버가 켜져 있고 모델이 받아져 있는지 확인 (꺼져 있으면 모든 속성이 unknown이 되므로)"""
        try:
            r = self.session.get(f"{self.host}/api/tags", timeout=5)
            r.raise_for_status()
        except requests.RequestException as e:
            raise RuntimeError(f"Ollama에 연결할 수 없음 ({self.host}, {e.__class__.__name__}): "
                               "`ollama serve` 실행 확인") from e
        names = {m["name"] for m in r.json().get("models", [])}
        if self.model not in names and f"{self.model}:latest" not in names:
            raise RuntimeError(f"Ollama 모델 없음: {self.model} → `ollama pull {self.model}` (있는 모델: "
                               f"{', '.join(sorted(names)) or '없음'})")


def make_vlm(cfg):
    """설정 vlm 절 → OllamaVLM (backend: none이면 NullVLM)"""
    cfg = dict(cfg or {})
    if cfg.pop("backend", "ollama") == "none":
        return NullVLM()
    return OllamaVLM(**cfg)


def merge_yolo_items(attrs, yolo_items):
    """VLM이 unknown이라고 한 가방·우산은 YOLO 검출로 보완 (보조 근거)"""
    attrs = dict(attrs)
    if attrs.get("bag") == UNKNOWN:
        for it in ("suitcase", "backpack", "handbag"):
            if it in yolo_items:
                attrs["bag"] = it
                break
    if attrs.get("carry") == UNKNOWN and "umbrella" in yolo_items:
        attrs["carry"] = "umbrella"
    return attrs
