"""리포트: report.md + PNG 차트 + metrics.json."""
from datetime import datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from .common import save_json  # noqa: E402

# 차트 팔레트 (dataviz 기본 팔레트, 라이트 모드)
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
NEUTRAL = "#b4b2ac"
SURFACE = "#fcfcfb"
INK, INK2, GRID = "#0b0b0b", "#52514e", "#e4e3df"
SEQ = ["#fcfcfb", "#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"]


def _style():
    plt.rcParams.update({
        "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
        "axes.edgecolor": GRID, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
        "text.color": INK, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
        "axes.spines.top": False, "axes.spines.right": False, "font.size": 10, "axes.titlesize": 11,
        "axes.titleweight": "bold", "legend.frameon": False, "lines.linewidth": 2,
    })


def _save(fig, path):
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)
    return Path(path).name


def chart_detection(det, path):
    _style()
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(9, 3.4))
    cams = list(det["per_camera"])
    rec = [det["per_camera"][c]["recall"] or 0 for c in cams]
    a1.bar(cams, rec, color=SERIES[0], width=0.55, edgecolor=SURFACE, linewidth=2)
    a1.set_ylim(0, 1.05)
    a1.set_title("Appearance recall by camera")
    a1.grid(axis="x", visible=False)
    for i, v in enumerate(rec):
        a1.text(i, v + 0.02, f"{v:.2f}", ha="center", va="bottom", color=INK2, fontsize=9)
    hist = det["sightings_per_appearance_hist"]
    ks = [str(k) for k in range(0, max([int(k) for k in hist] + [1]) + 1)]  # 0(놓침)부터 빠짐없이
    a2.bar(ks, [hist.get(k, 0) for k in ks], color=SERIES[0], width=0.55, edgecolor=SURFACE, linewidth=2)
    a2.set_title("Sightings per GT appearance")
    a2.set_xlabel("sightings (0 = missed)")
    a2.set_ylabel("appearances")
    a2.grid(axis="x", visible=False)
    return _save(fig, path)


def chart_attr_accuracy(attr, path):
    _style()
    fields = list(attr["fields"])
    n = np.array([max(1, attr["fields"][f]["n"]) for f in fields], float)
    c = np.array([attr["fields"][f]["correct"] for f in fields]) / n
    w = np.array([attr["fields"][f]["wrong"] + attr["fields"][f]["invalid"] for f in fields]) / n
    u = np.array([attr["fields"][f]["unknown"] for f in fields]) / n
    fig, ax = plt.subplots(figsize=(8, 3.8))
    y = np.arange(len(fields))[::-1]
    ax.barh(y, c, color=SERIES[0], height=0.6, label="correct", edgecolor=SURFACE, linewidth=2)
    ax.barh(y, w, left=c, color=SERIES[1], height=0.6, label="wrong", edgecolor=SURFACE, linewidth=2)
    ax.barh(y, u, left=c + w, color=NEUTRAL, height=0.6, label="unknown", edgecolor=SURFACE, linewidth=2)
    ax.set_yticks(y, fields)
    ax.set_xlim(0, 1)
    ax.set_xlabel("share of matched sightings")
    ax.set_title("Attribute accuracy by field")
    ax.grid(axis="y", visible=False)
    for yi, ci in zip(y, c):
        if ci >= 0.08:
            ax.text(0.01, yi, f"{ci:.2f}", va="center", ha="left", color="white", fontsize=8)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.08), ncol=3)
    return _save(fig, path)


def chart_confusion(attr, fields, path):
    from matplotlib.colors import LinearSegmentedColormap
    _style()
    cmap = LinearSegmentedColormap.from_list("seq_blue", SEQ)
    fig, axes = plt.subplots(1, len(fields), figsize=(6.2 * len(fields), 5.6))
    axes = np.atleast_1d(axes)
    for ax, f in zip(axes, fields):
        cf = attr["confusion"][f]
        m = np.array(cf["matrix"], float)
        rows = m.sum(1) > 0
        m, gt_labels = m[rows], [lab for lab, r in zip(cf["labels_gt"], rows) if r]
        cols = m.sum(0) > 0
        cols[: len(cf["labels_gt"])] |= np.isin(cf["labels_gt"], gt_labels)
        m, pred_labels = m[:, cols], [lab for lab, k in zip(cf["labels_pred"], cols) if k]
        norm = m / np.maximum(1, m.sum(1, keepdims=True))
        ax.imshow(norm, cmap=cmap, vmin=0, vmax=1, aspect="auto")
        ax.set_xticks(range(len(pred_labels)), pred_labels, rotation=45, ha="right")
        ax.set_yticks(range(len(gt_labels)), gt_labels)
        ax.set_xlabel("predicted (VLM)")
        ax.set_ylabel("ground truth")
        ax.set_title(f"{f} confusion (row-normalized, counts)")
        ax.grid(False)
        for i in range(m.shape[0]):
            for j in range(m.shape[1]):
                if m[i, j]:
                    ax.text(j, i, int(m[i, j]), ha="center", va="center", fontsize=8,
                            color="white" if norm[i, j] > 0.55 else INK)
    return _save(fig, path)


def chart_search(search, path):
    _style()
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 4.0), gridspec_kw={"width_ratios": [1, 1.6]})
    s = search["summary"]["final"]
    vals = [s.get("top1") or 0.0, s.get("top5") or 0.0]
    a1.bar(["Top-1", "Top-5"], vals, width=0.5, color=SERIES[0], edgecolor=SURFACE, linewidth=2)
    for xi, v in enumerate(vals):
        a1.text(xi, v + 0.02, f"{v:.2f}", ha="center", va="bottom", fontsize=9, color=INK2)
    a1.set_ylim(0, 1.12)
    a1.set_title(f"Search hit rate (all persons, n={s.get('n', 0)})")
    a1.grid(axis="x", visible=False)
    rows = [p for p in search["per_person"] if p.get("latency")]
    pids = [p["pid"] for p in rows]
    ready = [p["latency"]["ready_sec"] for p in rows]
    xs = np.arange(len(pids))
    a2.scatter(xs, [v if v is not None else np.nan for v in ready], s=40, color=SERIES[0], zorder=3,
               edgecolor=SURFACE, linewidth=1.5)
    a2.set_xticks(xs, pids, rotation=45 if len(pids) > 10 else 0)
    a2.set_ylabel("seconds after POST /api/cases/")
    a2.set_ylim(bottom=0)
    a2.set_title("Time until results (edge sent query embedding)")
    return _save(fig, path)


def chart_edge_lag(summary, path):
    _style()
    fig, ax = plt.subplots(figsize=(8, 3.4))
    for i, (cam, c) in enumerate(summary["cameras"].items()):
        s = c["series"]
        col = SERIES[i % len(SERIES)] if i < len(SERIES) else NEUTRAL
        ax.plot(s["t"], s["lag"], color=col, label=cam)
    ax.set_xlabel("elapsed (s)")
    ax.set_ylabel("lag_sec")
    ax.set_title("Edge lag over time")
    if len(summary["cameras"]) > 1:
        ax.legend(ncol=min(4, len(summary["cameras"])), fontsize=8)
    return _save(fig, path)


def chart_maxfeeds(res, path):
    """판정에 쓴 값을 그림: 전부 RTSP 면 최소 proc_fps(기준선 위 = 통과), 아니면 lag 기울기(기준선 아래 = 통과)."""
    _style()
    fig, ax = plt.subplots(figsize=(6, 3.4))
    runs, p = res["runs"], res["params"]
    rtsp = all(c["mode"] == "rtsp" for r in runs for c in r["summary"]["cameras"].values())
    key, thr, ylabel = (("min_proc_fps", p["fps_ratio"] * p["detect_fps"], "min proc_fps (frames/s)") if rtsp
                        else ("max_lag_slope", p["slope_thr"], "max lag slope (s per s)"))
    n = [r["num_cameras"] for r in runs]
    ys = [r[key] if r[key] is not None else np.nan for r in runs]
    ax.plot(n, ys, color=NEUTRAL, zorder=2)
    for state, col, lab in ((True, SERIES[0], "real-time"), (False, SERIES[7], "not real-time"),
                            (None, NEUTRAL, "undetermined")):
        pts = [(x, y) for r, x, y in zip(runs, n, ys) if r["realtime"] is state]
        if pts:
            ax.scatter(*zip(*pts), s=60, zorder=3, color=col, edgecolor=SURFACE, linewidth=2, label=lab)
    ax.axhline(thr, color=INK2, linestyle="--", linewidth=1)
    ax.text(max(n), thr, f"threshold {thr:g} ", va="bottom", ha="right", fontsize=8, color=INK2)
    ax.legend(loc="best", fontsize=8)
    ax.set_xticks(n)
    ax.set_xlabel("concurrent feeds (cameras)")
    ax.set_ylabel(ylabel)
    ax.set_title(f"Max real-time feeds = {res['max_realtime_feeds']}")
    return _save(fig, path)


# ------------------------------------------------------------------ markdown
def _f(v, nd=3, pct=False):
    if v is None:
        return "–"
    if isinstance(v, bool):
        return "O" if v else "X"
    if pct:
        return f"{v * 100:.1f}%"
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return str(v)


def _table(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(_f(c) if not isinstance(c, str) else c for c in r) + " |" for r in rows]
    return "\n".join(out)


def write_report(out_dir, metrics):
    out = Path(out_dir)
    charts = out / "charts"
    charts.mkdir(parents=True, exist_ok=True)
    meta = metrics["meta"]
    L = [f"# 평가 리포트 — {meta['dataset_name']}", ""]
    L += [f"- 생성: {meta['generated_at']}",
          f"- 데이터셋: `{meta['dataset']}` (시나리오 {meta['scenario_id']}, 카메라 {meta['num_cameras']}대, "
          f"{meta['duration_sec']}초, {meta['fps']}fps, 인물 {meta['num_persons']}명, 타깃 {meta['target']})",
          f"- 목격 기록 출처: {meta['sightings_source']} — 전체 {meta['num_sightings_raw']}건, 평가 대상 {meta['num_sightings']}건 "
          f"(범위 밖 제외 {meta['num_filtered_out']}건)",
          f"- 평가 대상: edge_id {meta.get('edge_id', '–')}, 카메라 {', '.join(meta.get('cams', []))}",
          f"- 매칭: IoU ≥ {meta['iou_thr']}, 프레임 없으면 ±{meta['frame_tol']} 프레임, 등장 구간 허용 오차 ±{meta['appear_tol_sec']}초"]
    if meta.get("warnings"):
        L += ["", "> " + "<br>".join(meta["warnings"])]
    L.append("")

    det = metrics.get("detection")
    if det:
        L += ["## 1. 등장 검출 (Change Detection)", ""]
        L += [_table(["지표", "값"], [
            ["GT 등장 구간 수", det["num_appearances"]],
            ["검출된 등장 (목격 ≥ 1)", det["num_detected"]],
            ["**등장 검출률**", _f(det["appearance_recall"], pct=True)],
            ["등장당 목격 수 (중복률, 1에 가까울수록 좋음)", _f(det["dup_per_detected_appearance"], 2)],
            ["목격 수 / 매칭 / 비매칭", f"{det['num_sightings']} / {det['num_matched']} / {det['num_unmatched']}"],
            ["비매칭 비율 (오검출·IoU 미달)", _f(det["unmatched_rate"], pct=True)],
            ["매칭됐지만 등장 구간 밖", det["num_matched_outside_appearance"]],
        ]), ""]
        L += ["### 카메라별", "", _table(["카메라", "등장", "검출", "검출률", "목격", "비매칭", "등장당 목격"], [
            [c, v["appearances"], v["detected"], _f(v["recall"], pct=True), v["sightings"], v["unmatched"],
             _f(v["dup_per_detected"], 2)] for c, v in det["per_camera"].items()]), ""]
        L += ["### 인물별", "", _table(["인물", "등장", "검출", "검출률", "목격"], [
            [p + (" (타깃)" if p == meta["target"] else ""), v["appearances"], v["detected"], _f(v["recall"], pct=True),
             v["sightings"]] for p, v in det["per_person"].items()]), ""]
        if det.get("unmatched_reasons"):
            L += ["비매칭 사유: " + ", ".join(f"{k} {v}" for k, v in det["unmatched_reasons"].items()), ""]
        L += [f"![detection](charts/{chart_detection(det, charts / 'detection.png')})", ""]

    attr = metrics.get("attributes")
    if attr and attr["num_sightings_evaluated"]:
        L += ["## 2. 속성 정확도 (VLM vs GT)", "",
              f"매칭된 목격 {attr['num_sightings_evaluated']}건 기준. 정확도 = 정답 / (정답 + 오답), `unknown`은 따로 셈. "
              f"soft = attributes.json 유사도 부분 점수 평균 (unknown = 0.3).", ""]
        L += [_table(["필드", "n", "정답", "오답", "unknown", "어휘 밖", "정확도", "정확도(unknown 포함)", "unknown 비율", "soft"], [
            [f, v["n"], v["correct"], v["wrong"], v["unknown"], v["invalid"], _f(v["accuracy"], pct=True),
             _f(v["accuracy_all"], pct=True), _f(v["unknown_rate"], pct=True), _f(v["soft"], 3)]
            for f, v in attr["fields"].items()]), ""]
        L += [f"- 매크로 평균 정확도: **{_f(attr['macro_accuracy'], pct=True)}**, 마이크로: {_f(attr['micro_accuracy'], pct=True)}", ""]
        L += [f"![attr](charts/{chart_attr_accuracy(attr, charts / 'attr_accuracy.png')})", ""]
        L += [f"![confusion](charts/{chart_confusion(attr, attr['color_fields'], charts / 'confusion_colors.png')})", ""]

    se = metrics.get("search")
    if se:
        L += ["## 3. 검색 (Top-k · 동선)", ""]
        if se.get("mock"):
            L += ["> **주의: MOCK 서버 결과** — 지표 계산 경로 검증용이며 실제 검색 성능이 아님.", ""]
        p = se["params"]
        L += [f"인물마다 GT 속성으로 수색 생성 (실종 시각 = 시나리오 시작, 위치 = 첫 등장 카메라, 반경 {p['radius_m']}m), "
              f"`emb_status=ready`(에지가 검색어 임베딩을 보내 랭킹 끝남) 또는 {p['timeout']}초까지 {p['poll']}초 간격 폴링. "
              "후보 pid = 동선 목격 과반의 pid.", "",
              "**해석 주의**",
              "- 검색어 = 그 인물의 GT 속성 9개 전부(`none` 포함) → 실제 신고로 아는 인상착의보다 정보가 많으므로 **상한값**이다.",
              "- 후보 pid는 동선 목격의 과반으로 정함(매칭 안 된 목격도 분모). 한 인물이 여러 후보로 쪼개지면 "
              "가장 높은 순위 조각 하나만 정답으로 보고, 동선 정밀도·재현율·편집거리도 그 조각 기준이다.",
              "- 검색 중 오류 난 인물은 **놓침으로 셈**(분모 유지), 후보 없음(유사 후보 없음)과 시간 안에 결과가 안 나온 경우"
              "(에지 꺼짐)도 놓침. GT 등장이 없는 인물은 검색하지 않음.",
              "- 검색은 서버의 모든 목격을 대상으로 한다(`--edge-id`는 검출·속성 평가에만 적용) → "
              "평가 전에 `clear_sightings`로 다른 기록을 지울 것.", ""]
        fs = se["summary"].get("final") or {}
        rows = []
        if fs.get("n"):
            rows.append([fs["n"], _f(fs["top1"], pct=True), _f(fs["top5"], pct=True),
                         _f(fs["route_precision_hits"], 3), _f(fs["route_recall_hits"], 3), _f(fs["route_recall_all"], 3),
                         _f(fs["norm_edit_dist_hits"], 3), _f(fs["norm_edit_dist_all"], 3)])
        L += [_table(["n", "Top-1", "**Top-5**", "동선 정밀도", "동선 재현율", "재현율(미검출=0)",
                      "편집거리", "편집거리(미검출=1)"], rows), ""]
        L += [f"- 최종 n = {fs.get('n', 0)} (그중 오류 {fs.get('n_error', 0)}명·후보 없음 {fs.get('n_no_match', 0)}명은 놓침으로 포함), "
              f"GT 등장 없어 제외 {se.get('num_skipped', 0)}명", ""]
        lat = se["latency"]
        L += [f"- 응답 시간: 검색 결과(임베딩 ready)까지 평균 {_f(lat['ready_sec_mean'], 2)}초 "
              f"(최대 {_f(lat['ready_sec_max'], 2)}), 타임아웃 {lat['num_timed_out']}건", ""]
        prow = []
        for pp in se["per_person"]:
            if pp.get("final"):
                fi = pp["final"]
                prow.append([pp["pid"] + (" (타깃)" if pp["pid"] == meta["target"] else ""), pp.get("role") or "",
                             fi["emb_status"] or "", _f(fi["hit_rank"]),
                             _f(fi["route_precision"], 2), _f(fi["route_recall"], 2),
                             "→".join(fi["route_cams"] or []) or "–", "→".join(fi["gt_cams"]) or "–",
                             _f(fi["norm_edit_dist"], 2), _f(pp["latency"]["ready_sec"], 2)])
            else:
                prow.append([pp["pid"], pp.get("role") or "", pp.get("skipped") or ("ERROR: " + pp.get("error", "")[:60])]
                            + [""] * 7)
        L += ["### 인물별", "", _table(["인물", "역할", "임베딩", "정답 순위", "정밀도", "재현율",
                                       "후보 동선", "정답 동선", "편집거리", "결과(초)"], prow), ""]
        L += [f"![search](charts/{chart_search(se, charts / 'search.png')})", ""]

    ed = metrics.get("edge")
    if ed:
        L += ["## 4. 에지 지표", ""]
        for run in ed["runs"]:
            s = run["summary"]
            L += [f"### {run['label']} (카메라 {s['num_cameras']}대)", ""]
            L += [_table(["카메라", "모드", "읽은 프레임", "처리 프레임", "버린 크롭", "크롭 큐 기울기(개/s)", "VLM 호출",
                          "VLM/처리", "VLM/전체", "proc_fps", "lag 평균", "lag 기울기(s/s)", "실시간", "판정 사유"], [
                [c, v.get("mode") or "", v["frames_read"], v["frames_detected"], v["crops_dropped"], _f(v["queue_slope"], 4),
                 v["vlm_calls"], _f(v["vlm_per_processed"], 4), _f(v["vlm_per_read"], 4), _f(v["proc_fps_mean"], 2),
                 _f(v["lag_mean"], 2), _f(v["lag_slope"], 4), _f(v["realtime"]), v["reason"]]
                for c, v in s["cameras"].items()]), ""]
            L += [f"- 전체 **VLM 호출 / 처리 프레임 = {_f(s['vlm_per_processed'], 4)}**, VLM 호출 / 읽은 전체 프레임 = "
                  f"{_f(s['vlm_per_read'], 4)}" + (f", VLM 호출 / 영상 전체 프레임 = {_f(s.get('vlm_per_video_frames'), 4)}"
                                                    if s.get("vlm_per_video_frames") is not None else ""), ""]
            L += [f"![lag](charts/{chart_edge_lag(s, charts / ('edge_lag_' + run['slug'] + '.png'))})", ""]
        mf = ed.get("maxfeeds")
        if mf:
            L += ["### 처리 가능 피드 수", "",
                  _rule_text(mf["params"]), "",
                  _table(["실행", "카메라 수", "최소 proc_fps", "최대 lag 기울기", "최대 마지막 lag", "실시간", "판정 사유"], [
                      [r["run"], r["num_cameras"], _f(r["min_proc_fps"], 2), _f(r["max_lag_slope"], 4),
                       _f(r["max_lag_last"], 2), _f(r["realtime"]), r["reason"]] for r in mf["runs"]]), "",
                  f"- **최대 실시간 피드 수 = {mf['max_realtime_feeds']}**", "",
                  f"![maxfeeds](charts/{chart_maxfeeds(mf, charts / 'edge_maxfeeds.png')})", ""]
        if ed.get("mock"):
            L.insert(L.index("## 4. 에지 지표") + 1, "\n> **주의: 가짜 edge_metrics** — 리포트 경로 검증용.")

    L += ["## 부록", "", "- 원자료: `metrics.json`, `matches.json`, `sightings.json`(서버에서 받은 경우)",
          f"- 명령: `{meta.get('command', '')}`", ""]
    (out / "report.md").write_text("\n".join(L), encoding="utf-8")
    slim = dict(metrics)
    if "edge" in slim:  # 시계열은 metrics.json 에서 제외
        slim = {**slim, "edge": _strip_series(slim["edge"])}
    save_json(slim, out / "metrics.json")
    return out / "report.md"


def _rule_text(p):
    return (f"실시간 판정 (계약 §6): RTSP는 평균 proc_fps ≥ {p['fps_ratio']}×detect_fps({p['detect_fps']:g}) 그리고 "
            f"버린 크롭 0·크롭 큐 기울기 ≤ {p['queue_slope_thr']}개/s, "
            f"파일 모드는 lag 기울기 ≤ {p['slope_thr']} s/s·마지막 lag ≤ {p['lag_thr']}초. "
            f"카메라별 행이 {p['min_rows']}개 미만이면 판정 불가(–) — 계산에서 뺌.")


def _strip_series(ed):
    import copy
    ed = copy.deepcopy(ed)
    for run in ed.get("runs", []):
        for c in run["summary"]["cameras"].values():
            c.pop("series", None)
    for r in (ed.get("maxfeeds") or {}).get("runs", []):
        for c in r["summary"]["cameras"].values():
            c.pop("series", None)
    return ed


def now_str():
    return datetime.now().astimezone().isoformat(timespec="seconds")
