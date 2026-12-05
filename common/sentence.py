"""인상착의 속성 → 영어 정규 문장 (참조 구현).

서버(검색어 문장)와 에지(목격 설명 문장)는 반드시 이 규칙과 같은 결과를 내야 한다.
두 쪽 모두 이 파일을 복사해 쓰고, attributes.json 의 sentence.test_vectors 로 검증한다.

    python3 common/sentence.py   # 테스트 벡터 검증
"""
import json
import re
from pathlib import Path

VOCAB_PATH = Path(__file__).resolve().parent / "attributes.json"


def load_vocab(path=VOCAB_PATH):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _val(attrs, key, unknown="unknown"):
    v = attrs.get(key)
    return None if v in (None, "", unknown) else v


def _join(items):
    if len(items) <= 2:
        return " and ".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def build_sentence(attrs, vocab):
    fields, colors = vocab["fields"], vocab["colors"]
    unknown = vocab["unknown_value"]

    age = _val(attrs, "age_group", unknown) or "unknown"
    gender = _val(attrs, "gender", unknown) or "unknown"
    subject = vocab["sentence"]["subject"][age][gender]

    def garment(type_key, color_key, fallback_tpl):
        t, c = _val(attrs, type_key, unknown), _val(attrs, color_key, unknown)
        if t is None and c is None:
            return None
        cword = colors[c]["en"] + " " if c else ""
        tpl = fields[type_key]["values"][t]["en"] if t else fallback_tpl
        return tpl.replace("{c}", cword)

    def item(key):
        v = _val(attrs, key, unknown)
        return fields[key]["values"][v]["en"] if v else ""

    wear = [p for p in (garment("top_type", "top_color", "a {c}top"),
                        garment("bottom_type", "bottom_color", "{c}bottoms"),
                        item("hat")) if p]
    carry = [p for p in (item("bag"), item("carry")) if p]

    s = "a photo of " + subject
    if wear:
        s += " wearing " + _join(wear)
    if carry:
        s += ", carrying " + _join(carry)
    s += "."
    return re.sub(r"\ba ([aeiou])", r"an \1", s)


if __name__ == "__main__":
    vocab = load_vocab()
    ok = True
    for tv in vocab["sentence"]["test_vectors"]:
        got = build_sentence(tv["attrs"], vocab)
        mark = "OK " if got == tv["sentence"] else "FAIL"
        ok &= got == tv["sentence"]
        print(mark, got)
        if got != tv["sentence"]:
            print("     expected:", tv["sentence"])
    raise SystemExit(0 if ok else 1)
