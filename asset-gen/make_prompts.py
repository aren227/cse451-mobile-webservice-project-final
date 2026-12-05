"""인물 카탈로그 → 이미지 생성 / image-to-3D 프롬프트 시트.

    python3 asset-gen/make_prompts.py
    → asset-gen/prompts/persons_prompts.md  (사람이 보면서 복사·붙여넣기)
    → asset-gen/prompts/persons_prompts.csv (스크립트·API용)
"""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VOCAB = json.loads((ROOT.parent / "common" / "attributes.json").read_text(encoding="utf-8"))
PERSONS = json.loads((ROOT / "persons.json").read_text(encoding="utf-8"))["persons"]

AGE_EN = {"child": "8-year-old", "young": "25-year-old", "middle": "50-year-old", "senior": "75-year-old"}
GENDER_EN = {
    ("child", "male"): "boy", ("child", "female"): "girl",
}
EXTRA = {
    "senior": "gray hair, slightly hunched posture",
    "child": "child body proportions",
}


def color(c):
    return VOCAB["colors"][c]["en"]


def phrase(field, value, c=None):
    if value in (None, "none"):
        return ""
    tpl = VOCAB["fields"][field]["values"][value]["en"]
    return tpl.replace("{c}", color(c) + " " if c else "")


def image_prompt(a):
    age, gender = a["age_group"], a["gender"]
    noun = GENDER_EN.get((age, gender), "man" if gender == "male" else "woman")
    top = phrase("top_type", a["top_type"], a["top_color"])
    bottom = phrase("bottom_type", a["bottom_type"], a["bottom_color"])
    hat = phrase("hat", a["hat"])
    items = [p for p in (phrase("bag", a["bag"]), phrase("carry", a["carry"])) if p]

    parts = [
        "full-body front view of a single East Asian " + f"{AGE_EN[age]} {noun}",
        f"wearing {top} and {bottom}" + (f" and {hat}" if hat else ""),
    ]
    if items:
        parts.append("holding/carrying " + " and ".join(items))
    if age in EXTRA:
        parts.append(EXTRA[age])
    parts += [
        "standing naturally in a relaxed pose facing the camera, arms down at the sides, items held naturally, feet slightly apart",
        "plain white background, even studio lighting, no shadow",
        "realistic proportions, stylized realistic 3D game character, clean simple clothing without logos or text",
        "whole body visible from head to shoes, centered",
    ]
    return ", ".join(parts)


def ko_label(a):
    v = VOCAB["fields"]
    def ko(field, value):
        if field.endswith("_color"):
            return VOCAB["colors"][value]["ko"]
        return v[field]["values"][value]["ko"]
    s = f"{ko('gender', a['gender'])} / {ko('age_group', a['age_group'])} / " \
        f"상의 {ko('top_color', a['top_color'])} {ko('top_type', a['top_type'])} / " \
        f"하의 {ko('bottom_color', a['bottom_color'])} {ko('bottom_type', a['bottom_type'])}"
    extras = [ko(f, a[f]) for f in ("hat", "bag", "carry") if a[f] != "none"]
    return s + (" / " + ", ".join(extras) if extras else "")


def main():
    out = ROOT / "prompts"
    out.mkdir(exist_ok=True)
    rows = []
    for p in PERSONS:
        a = p["attributes"]
        rows.append({"pid": p["pid"], "priority": p["priority"], "role": p["role"],
                     "label_ko": ko_label(a), "image_prompt": image_prompt(a)})

    with open(out / "persons_prompts.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    lines = [
        "# 인물 에셋 생성 프롬프트 시트",
        "",
        "생성 순서: priority 1 → 2 → 3. 각 인물마다",
        "1. **이미지 생성**: 아래 프롬프트로 2~4장 생성 → 레이블과 가장 잘 맞는 1장을 `asset-gen/raw/images/<pid>.png`로 저장",
        "2. **image-to-3D**: 그 이미지를 Tripo/Meshy에 업로드 → 3D 생성(**리깅 불필요**, 정적 메시) → GLB로 `asset-gen/raw/models/<pid>.glb` 저장",
        "3. 생성 결과의 옷 색·종류가 레이블과 다르면 `persons.json`을 실제 결과에 맞게 수정",
        "",
        "공통 권장 설정: 삼각형 30k 이하(저폴리 옵션 있으면 선택), 텍스처 1024~2048, 내보내기 GLB(텍스처 포함). FBX/OBJ만 되면 그것도 가능.",
        "",
    ]
    for r in rows:
        lines += [
            f"## {r['pid']} · priority {r['priority']} · {r['role']}",
            f"레이블: {r['label_ko']}",
            "",
            "```text",
            r["image_prompt"],
            "```",
            "",
        ]
    (out / "persons_prompts.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"{len(rows)} prompts → {out}")


if __name__ == "__main__":
    main()
