"""VLM 모델 비교: 크롭 폴더 + (선택) 정답 JSON → 필드별 정확도·지연시간.

    python -m edge.bench_vlm --crops runs/crops --labels labels.json --models qwen3-vl:4b-instruct,gemma3:4b
labels.json 형식: {"파일명.jpg": {"gender": "male", "top_color": "gray", ... (모르는 필드는 null 또는 생략)}}
모델은 한 번에 하나만 올리고, 끝나면 내림 (keep_alive=0) → 메모리 절약.
"""
import argparse
import json
import statistics
import time
from pathlib import Path

import cv2
import numpy as np

from .attributes import OllamaVLM
from .vocab import FIELDS, UNKNOWN, VOCAB


def sim(field, a, b):
    """부분 점수 (attributes.json similarity)"""
    if a == b:
        return 1.0
    key = "colors" if field in ("top_color", "bottom_color") else field
    for x, y, s in VOCAB["similarity"].get(key, []):
        if {x, y} == {a, b}:
            return s
    return 0.0


def bench_model(model, files, labels, args):
    vlm = OllamaVLM(model, host=args.host, keep_alive="10m", timeout=120)
    # 첫 호출은 모델 로드 시간 포함 → 따로 기록 (빈 이미지로 해서 실제 크롭이 캐시 이득을 못 보게)
    t0 = time.perf_counter()
    vlm.extract(np.full((256, 100, 3), 127, np.uint8))
    cold = time.perf_counter() - t0
    rows, lat = [], []
    for p in files:
        t0 = time.perf_counter()
        attrs = vlm.extract(cv2.imread(str(p)))
        sec = time.perf_counter() - t0
        lat.append(sec)
        rows.append({"file": p.name, "latency": round(sec, 3), "attrs": attrs})
        if args.verbose:
            print(f"  {p.name}: {sec:.2f}s {json.dumps(attrs)}")
    vlm.session.post(f"{args.host}/api/generate", json={"model": model, "keep_alive": 0}, timeout=30)  # 모델 내림

    res = {"model": model, "n": len(files), "cold_sec": round(cold, 2), "lat_mean": round(statistics.mean(lat), 3),
           "lat_p50": round(statistics.median(lat), 3), "lat_max": round(max(lat), 3),
           "unknown_rate": round(sum(v == UNKNOWN for r in rows for v in r["attrs"].values()) / (9 * len(rows)), 3),
           "rows": rows}
    if labels:
        acc, part = {}, {}
        for f in FIELDS:
            pairs = [(labels[r["file"]][f], r["attrs"][f]) for r in rows
                     if r["file"] in labels and labels[r["file"]].get(f) is not None]
            if pairs:
                acc[f] = round(sum(g == p for g, p in pairs) / len(pairs), 3)
                part[f] = round(sum(sim(f, g, p) for g, p in pairs) / len(pairs), 3)
        res["acc"], res["partial"] = acc, part
        res["acc_mean"] = round(statistics.mean(acc.values()), 3) if acc else None
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--crops", required=True, help="크롭 이미지 폴더 (jpg/png)")
    ap.add_argument("--labels", help="정답 JSON {file: attributes}")
    ap.add_argument("--models", default="qwen3-vl:4b-instruct,qwen3-vl:2b-instruct,gemma3:4b")
    ap.add_argument("--host", default="http://127.0.0.1:11434")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out", help="결과 JSON 저장 경로")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    files = sorted(p for p in Path(args.crops).iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    labels = json.loads(Path(args.labels).read_text()) if args.labels else None
    if labels:
        files = [p for p in files if p.name in labels] or files
    if args.limit:
        files = files[:args.limit]
    results = []
    for m in args.models.split(","):
        print(f"== {m} ({len(files)}장)")
        results.append(bench_model(m.strip(), files, labels, args))

    print(f"\n{'model':<24}{'cold(s)':>8}{'mean(s)':>9}{'p50(s)':>8}{'max(s)':>8}{'unk':>6}{'acc':>7}")
    for r in results:
        acc = f"{r['acc_mean']:.3f}" if r.get("acc_mean") is not None else "-"
        print(f"{r['model']:<24}{r['cold_sec']:>8.2f}{r['lat_mean']:>9.2f}{r['lat_p50']:>8.2f}{r['lat_max']:>8.2f}"
              f"{r['unknown_rate']:>6.2f}{acc:>7}")
    if labels:
        print("\n필드별 정확도 (완전 일치 / 부분 점수)")
        print(f"{'field':<14}" + "".join(f"{r['model'][:22]:>24}" for r in results))
        for f in FIELDS:
            cells = [f"{r['acc'].get(f, float('nan')):.2f} / {r['partial'].get(f, float('nan')):.2f}" for r in results]
            print(f"{f:<14}" + "".join(f"{c:>24}" for c in cells))
    if args.out:
        Path(args.out).write_text(json.dumps(results, ensure_ascii=False, indent=1))
        print("저장:", args.out)


if __name__ == "__main__":
    main()
