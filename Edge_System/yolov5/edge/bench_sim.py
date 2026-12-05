"""검색 점수 근거 측정: 속성 점수 vs 문장 코사인 vs 사진 코사인, 사진끼리 같은 사람 판정.

Unity 데이터셋의 정답 bbox로 인물별 크롭(가장 크게, 가리지 않고 보이는 프레임)을 잘라 검색어와 비교한다.
목격 문장은 정답 속성으로 만든다 = VLM이 완벽하게 읽었다고 가정한 경우.

    cd Edge_System/yolov5
    .venv/bin/python -m edge.bench_sim --dataset ../../dataset/SMOKE --out runs/sim_check
"""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from .bestshot import crop_image
from .embedder import ClipEmbedder
from .vocab import UNKNOWN, VOCAB, build_sentence


def attr_score(query, attrs):
    """서버 search/scoring.py의 attr_score와 같은 계산: 지정한 항목만 가중 평균 (미지정은 무시)"""
    w, sim = VOCAB["score_weights"], VOCAB["similarity"]
    num = den = 0.0
    for f, q in query.items():
        if q in (None, "", UNKNOWN):
            continue
        s = attrs.get(f)
        if s in (None, "", UNKNOWN):
            v = float(sim["unknown_score"])
        elif s == q:
            v = 1.0
        else:
            key = "colors" if VOCAB["fields"][f].get("palette") == "colors" else f
            v = next((float(x) for a, b, x in sim.get(key, []) if {a, b} == {q, s}), 0.0)
        num += w.get(f, 0.0) * v
        den += w.get(f, 0.0)
    return num / den if den else None


def best_crops(ds, pids, min_vis=0.95):
    """인물별로 bbox가 가장 크고 vis ≥ min_vis, 화면에 잘리지 않은 프레임의 크롭 (에지와 같은 crop_image)"""
    man = json.loads((ds / "manifest.json").read_text(encoding="utf-8"))
    best = {}
    for cam in man["cameras"]:
        with open(ds / "gt" / f"{cam['id']}.jsonl", encoding="utf-8") as fp:
            for line in fp:
                r = json.loads(line)
                for o in r["objs"]:
                    h = o["bbox"][3] - o["bbox"][1]
                    if o["pid"] in pids and o["vis"] >= min_vis and not o["trunc"] and h > best.get(o["pid"], (0,))[0]:
                        best[o["pid"]] = (h, cam["id"], r["f"], o["bbox"])
    crops = {}
    for pid, (_, cam, f, box) in best.items():
        cap = cv2.VideoCapture(str(ds / f"{cam}.mp4"))
        cap.set(cv2.CAP_PROP_POS_FRAMES, f)
        ok, img = cap.read()
        cap.release()
        if ok:
            crops[pid] = {"img": crop_image(img, box), "cam": cam, "frame": f}
    return crops, {p["pid"]: p["attributes"] for p in man["persons"]}


def best_crops_per_camera(ds, pids, min_vis=0.9, min_h=80):
    """(인물, 카메라)마다 가장 큰 크롭 1장 (에지 업로드 조건 min_box_h 80px 이상)"""
    man = json.loads((ds / "manifest.json").read_text(encoding="utf-8"))
    best = {}
    for cam in man["cameras"]:
        with open(ds / "gt" / f"{cam['id']}.jsonl", encoding="utf-8") as fp:
            for line in fp:
                r = json.loads(line)
                for o in r["objs"]:
                    h, k = o["bbox"][3] - o["bbox"][1], (o["pid"], cam["id"])
                    if o["pid"] in pids and o["vis"] >= min_vis and not o["trunc"] and h >= min_h \
                            and h > best.get(k, (0,))[0]:
                        best[k] = (h, r["f"], o["bbox"])
    crops = {}
    for (pid, cam), (_, f, box) in best.items():
        cap = cv2.VideoCapture(str(ds / f"{cam}.mp4"))
        cap.set(cv2.CAP_PROP_POS_FRAMES, f)
        ok, img = cap.read()
        cap.release()
        if ok:
            crops[(pid, cam)] = crop_image(img, box)
    return crops


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--target", default="P01", help="검색어로 쓸 인물 (보통 실종자)")
    ap.add_argument("--pids", default="P01,P03,P04,P02,P05,P06,P07", help="비교할 인물")
    ap.add_argument("--out", help="크롭 시트·결과 JSON 저장 폴더")
    args = ap.parse_args()

    pids = args.pids.split(",")
    crops, persons = best_crops(Path(args.dataset), set(pids))
    pids = [p for p in pids if p in crops]
    emb = ClipEmbedder()
    img = {p: emb.image(crops[p]["img"]) for p in pids}
    target = persons[args.target]
    res = {"dataset": args.dataset, "target": args.target,
           "crops": {p: {"cam": crops[p]["cam"], "frame": crops[p]["frame"]} for p in pids}}

    def compare(name, query):
        q = emb.text(build_sentence(query))
        rows = [{"pid": p, "attributes": persons[p], "attr": attr_score(query, persons[p]),
                 "img_cos": float(q @ img[p]), "sent_cos": float(q @ emb.text(build_sentence(persons[p])))}
                for p in pids]
        res[name] = {"query": query, "sentence": build_sentence(query), "rows": rows}
        print(f"\n## {name}: {build_sentence(query)}\n\n| 인물 | 속성 점수 | 사진 코사인 | 문장 코사인 |\n|---|---|---|---|")
        for r in rows:
            print(f"| {r['pid']} | {r['attr']:.2f} | {r['img_cos']:.3f} | {r['sent_cos']:.3f} |")

    # 1) 실종자 인상착의 전부 / 2) 상의만 지정 (폼을 다 못 채운 경우)
    compare("full_query", dict(target))
    compare("partial_query", {"top_type": target["top_type"], "top_color": target["top_color"]})

    # 3) 상의·하의 색을 뒤바꾼 검색어 → 실종자 사진과의 사진 코사인
    swapped = dict(target, top_color=target["bottom_color"], bottom_color=target["top_color"])
    res["swapped_colors"] = [{"query": a, "sentence": build_sentence(a), "attr": attr_score(a, target),
                              "img_cos": float(emb.text(build_sentence(a)) @ img[args.target])}
                             for a in (target, swapped)]
    print(f"\n## swapped_colors ({args.target} 사진)\n\n| 검색어 | 속성 점수 | 사진 코사인 |\n|---|---|---|")
    for r in res["swapped_colors"]:
        print(f"| {r['sentence']} | {r['attr']:.2f} | {r['img_cos']:.3f} |")

    # 4) 같은 사람 판정(묶기·"이 사람 맞음"·확정 알림)의 근거: 사진↔사진 코사인, 같은 사람(다른 카메라) vs 다른 사람
    per_cam = best_crops_per_camera(Path(args.dataset), set(pids))
    vec = {k: emb.image(c) for k, c in per_cam.items()}
    same, diff = [], []
    keys = sorted(vec)
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            (same if a[0] == b[0] else diff).append(float(vec[a] @ vec[b]))
    tau = 0.85
    res["image_pairs"] = {"crops": [list(k) for k in keys], "same": same, "diff": diff}
    print(f"\n## image_pairs (사진↔사진, 인물·카메라별 크롭 {len(keys)}장)\n\n| 쌍 | 개수 | 최소 | 평균 | 최대 | ≥ {tau} |\n|---|---|---|---|---|---|")
    for name, v in (("같은 사람, 다른 카메라", same), ("다른 사람", diff)):
        if v:
            print(f"| {name} | {len(v)} | {min(v):.3f} | {np.mean(v):.3f} | {max(v):.3f} | {sum(c >= tau for c in v)} |")

    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        sheet = [cv2.copyMakeBorder(crops[p]["img"], 0, 0, 4, 4, cv2.BORDER_CONSTANT, value=(255, 255, 255)) for p in pids]
        cv2.imwrite(str(out / "crops.jpg"), np.hstack(sheet), [cv2.IMWRITE_JPEG_QUALITY, 85])
        (out / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n저장: {out}/crops.jpg (순서 {', '.join(pids)}), {out}/result.json")


if __name__ == "__main__":
    main()
