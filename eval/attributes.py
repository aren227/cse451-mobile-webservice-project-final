"""속성 정확도: 매칭된 목격의 attributes vs 그 인물의 GT 속성.

필드별 correct / wrong / unknown / invalid(어휘 밖·누락).
accuracy = correct / (correct + wrong + invalid)  ("unknown" 제외),
accuracy_all = correct / 전체, soft = attributes.json similarity 기준 평균 부분 점수.
"""
from collections import defaultdict

from .common import ATTR_FIELDS, COLOR_FIELDS, field_values, load_vocab, similarity


def _rate(a, b):
    return round(a / b, 4) if b else None


def attribute_metrics(ds, sightings, matches, vocab=None, fields=ATTR_FIELDS):
    vocab = vocab or load_vocab()
    unknown = vocab.get("unknown_value", "unknown")
    by_id = {s.get("id"): s for s in sightings}
    stats = {f: defaultdict(float) for f in fields}
    conf = {}
    for f in fields:
        vals = field_values(vocab, f)
        conf[f] = {"labels_gt": vals, "labels_pred": vals + [unknown, "invalid"],
                   "matrix": [[0] * (len(vals) + 2) for _ in vals]}
    per_pid = defaultdict(lambda: defaultdict(int))
    n_eval = 0
    for m in matches:
        pid = m.get("pid")
        s = by_id.get(m.get("id"))
        if not pid or s is None:
            continue
        gt = ds.attrs(pid)
        pred = s.get("attributes") or {}
        n_eval += 1
        for f in fields:
            g = gt.get(f)
            if g in (None, "", unknown):
                stats[f]["gt_missing"] += 1
                continue
            p = pred.get(f)
            st = stats[f]
            st["n"] += 1
            vals = conf[f]["labels_gt"]
            if p == unknown:
                st["unknown"] += 1
                col = len(vals)
            elif p not in vals:
                st["invalid"] += 1
                col = len(vals) + 1
            elif p == g:
                st["correct"] += 1
                col = vals.index(p)
            else:
                st["wrong"] += 1
                col = vals.index(p)
            st["soft"] += similarity(vocab, f, g, p) if p in vals or p == unknown else 0.0
            if g in vals:
                conf[f]["matrix"][vals.index(g)][col] += 1
            per_pid[pid]["n"] += 1
            per_pid[pid]["correct"] += int(p == g)
            per_pid[pid]["known"] += int(p != unknown)

    fields_out = {}
    for f in fields:
        st = stats[f]
        n = int(st["n"])
        known = int(st["correct"] + st["wrong"] + st["invalid"])
        fields_out[f] = {
            "n": n, "correct": int(st["correct"]), "wrong": int(st["wrong"]), "unknown": int(st["unknown"]),
            "invalid": int(st["invalid"]), "gt_missing": int(st["gt_missing"]),
            "accuracy": _rate(st["correct"], known), "accuracy_all": _rate(st["correct"], n),
            "unknown_rate": _rate(st["unknown"], n), "soft": _rate(st["soft"], n),
        }
    accs = [v["accuracy"] for v in fields_out.values() if v["accuracy"] is not None]
    tot_c = sum(v["correct"] for v in fields_out.values())
    tot_k = sum(v["correct"] + v["wrong"] + v["invalid"] for v in fields_out.values())
    return {
        "num_sightings_evaluated": n_eval,
        "fields": fields_out,
        "macro_accuracy": round(sum(accs) / len(accs), 4) if accs else None,
        "micro_accuracy": _rate(tot_c, tot_k),
        "per_person": {pid: {"n": d["n"], "accuracy": _rate(d["correct"], d["known"]),
                             "unknown_rate": _rate(d["n"] - d["known"], d["n"])} for pid, d in sorted(per_pid.items())},
        "confusion": conf,
        "color_fields": COLOR_FIELDS,
    }
