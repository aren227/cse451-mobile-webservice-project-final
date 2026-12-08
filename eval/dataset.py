"""데이터셋 로더 (contracts §4)."""
import json
from pathlib import Path

from .common import frame_time, merge_values, parse_iso


class Dataset:
    def __init__(self, root):
        self.root = Path(root)
        self.name = self.root.name
        if (self.root / "INCOMPLETE.txt").exists():  # contracts §4.3: 렌더가 중간에 멈춘 데이터셋은 거부
            raise ValueError(f"{self.root}: INCOMPLETE.txt 가 있음 (렌더 중단) → 평가하지 않음")
        with open(self.root / "manifest.json", encoding="utf-8") as f:
            self.manifest = json.load(f)
        m = self.manifest
        self.scenario_id = m.get("scenario_id", self.name)
        self.fps = m["fps"]
        self.start = parse_iso(m["start_time"])
        self.duration = float(m["duration_sec"])
        self.resolution = tuple(m["resolution"])
        self.cameras = {c["id"]: c for c in m["cameras"]}
        self.persons = {p["pid"]: p for p in m.get("persons", [])}
        for p in self.persons.values():  # GT 의 navy·brown·jeans 등 → 지금 어휘의 값 (attributes.json merged_*)
            if p.get("attributes"):
                p["attributes"] = merge_values(p["attributes"])
        self.target = m.get("target")
        self.gt = {}  # cam → {f: [obj]}
        for cid in self.cameras:
            p = self.root / "gt" / f"{cid}.jsonl"
            rows = {}
            if p.exists():
                with open(p, encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line:
                            r = json.loads(line)
                            rows[int(r["f"])] = r.get("objs", [])
            self.gt[cid] = rows
        tp = self.root / "tracks.json"
        self.tracks = json.load(open(tp, encoding="utf-8")) if tp.exists() else {"persons": {}}

    def restrict_cameras(self, cams):
        """일부 카메라만 평가 (--cams). 다른 카메라의 등장·GT 는 이후 계산에서 빠짐."""
        unknown = [c for c in cams if c not in self.cameras]
        if unknown:
            raise ValueError(f"manifest 에 없는 카메라: {unknown}")
        self.cameras = {c: self.cameras[c] for c in cams}
        self.gt = {c: self.gt[c] for c in cams}

    def attrs(self, pid):
        return (self.persons.get(pid) or {}).get("attributes", {})

    def appearances(self):
        """전체 등장 구간 (pid, cam, f_in, f_out, t_in, t_out, idx) 목록, t_in 순."""
        out = []
        for pid, p in self.tracks.get("persons", {}).items():
            for a in p.get("appearances", []):
                if a["cam"] in self.cameras:
                    out.append({"pid": pid, **a})
        out.sort(key=lambda a: (a["f_in"], a["cam"], a["pid"]))
        for i, a in enumerate(out):
            a["idx"] = i
        return out

    def gt_route(self, pid):
        """정답 동선 = appearances 를 t_in 순으로 정렬한 카메라 순서."""
        apps = [a for a in (self.tracks.get("persons", {}).get(pid) or {}).get("appearances", [])
                if a["cam"] in self.cameras]
        apps = sorted(apps, key=lambda a: (parse_iso(a["t_in"]) if a.get("t_in") else a["f_in"], a["cam"]))
        return [a["cam"] for a in apps]

    def first_appearance(self, pid):
        apps = [a for a in (self.tracks.get("persons", {}).get(pid) or {}).get("appearances", [])
                if a["cam"] in self.cameras]
        return min(apps, key=lambda a: a["f_in"]) if apps else None

    def frame_of(self, t):
        return int(round((t - self.start).total_seconds() * self.fps))

    def time_of(self, f):
        return frame_time(self.start, f, self.fps)

    def total_frames(self):
        return int(round(self.duration * self.fps))
