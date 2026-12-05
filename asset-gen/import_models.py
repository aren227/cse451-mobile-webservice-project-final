"""생성한 인물 모델을 Unity 프로젝트로 옮기고 진행 상황을 보여줌.

사람이 할 일: asset-gen/raw/images/<pid>.png, asset-gen/raw/models/<pid>.glb(또는 .fbx/.obj/.gltf) 저장
그다음:
    python3 asset-gen/import_models.py           # 상태표 + Unity로 복사
    python3 asset-gen/import_models.py --check   # 상태표만
→ unity-virtual-world/Assets/Characters/<pid>/<pid>.<ext>
→ Unity 메뉴 CSE451/Setup Character Prefabs 로 프리팹 생성
"""
import argparse
import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RAW_IMG = ROOT / "raw" / "images"
RAW_MODEL = ROOT / "raw" / "models"
UNITY_CHARS = ROOT.parent / "unity-virtual-world" / "Assets" / "Characters"
MODEL_EXTS = (".glb", ".gltf", ".fbx", ".obj")
WARN_MB = 30


def sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def find_model(pid):
    for ext in MODEL_EXTS:
        p = RAW_MODEL / f"{pid}{ext}"
        if p.exists():
            return p
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="복사하지 않고 상태만 출력")
    args = ap.parse_args()

    persons = json.loads((ROOT / "persons.json").read_text(encoding="utf-8"))["persons"]
    known = {p["pid"] for p in persons}
    rows, copied = [], 0

    for p in persons:
        pid = p["pid"]
        img = (RAW_IMG / f"{pid}.png").exists() or (RAW_IMG / f"{pid}.jpg").exists()
        model = find_model(pid)
        state, size = "-", ""
        if model:
            size = f"{model.stat().st_size / 1e6:.1f}MB"
            dst = UNITY_CHARS / pid / f"{pid}{model.suffix.lower()}"
            if dst.exists() and sha1(dst) == sha1(model):
                state = "Unity에 있음"
            elif args.check:
                state = "복사 필요"
            else:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(model, dst)
                # .gltf는 텍스처·bin 파일이 따로 있으므로 같은 이름으로 시작하는 파일도 함께 복사
                if model.suffix.lower() == ".gltf":
                    for extra in RAW_MODEL.glob(f"{pid}*"):
                        if extra != model:
                            shutil.copy2(extra, dst.parent / extra.name)
                state, copied = "복사함", copied + 1
            if model.stat().st_size / 1e6 > WARN_MB:
                state += f" (⚠ {WARN_MB}MB 초과 — 저폴리/텍스처 축소 권장)"
        rows.append((pid, p["priority"], p["role"], "O" if img else "-", size or "-", state))

    print(f"{'pid':4} {'우선':4} {'역할':13} {'이미지':4} {'모델':8} 상태")
    for r in rows:
        print(f"{r[0]:4} {r[1]:<4} {r[2]:13} {r[3]:^4} {r[4]:8} {r[5]}")

    done = sum(1 for r in rows if r[4] != "-")
    p1 = [r for r in rows if r[1] == 1]
    print(f"\n모델 {done}/{len(rows)}명 (priority 1: {sum(1 for r in p1 if r[4] != '-')}/{len(p1)})"
          + ("" if args.check else f", 이번에 복사 {copied}개"))

    strays = [f.name for f in RAW_MODEL.glob("*") if f.suffix.lower() in MODEL_EXTS and f.stem not in known] \
        if RAW_MODEL.exists() else []
    if strays:
        print("⚠ 카탈로그에 없는 파일명:", ", ".join(strays), "→ <pid>.<확장자> 형식으로 이름 변경")


if __name__ == "__main__":
    main()
