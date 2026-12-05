"""목격 기록 내려받기: GET /api/sightings/ (전체 페이지) → JSON.

    python -m eval.export --server http://127.0.0.1:8000 --out eval/out/S1/sightings.json [--from ISO --to ISO]
"""
import argparse

from .api import ApiClient
from .common import save_json


def export_sightings(client, cameras=None, t_from=None, t_to=None, page_size=100, edge_id=None):
    """카메라 목록이 있으면 카메라별로 받아 합침 (없으면 전체). edge_id 는 서버에서 거름 (§5.3)."""
    if not cameras:
        return client.list_sightings(t_from=t_from, t_to=t_to, page_size=page_size, edge_id=edge_id)
    out, seen = [], set()
    for cam in cameras:
        for s in client.list_sightings(camera=cam, t_from=t_from, t_to=t_to, page_size=page_size, edge_id=edge_id):
            if s["id"] not in seen:
                seen.add(s["id"])
                out.append(s)
    out.sort(key=lambda s: (s.get("t_best") or "", s["id"]))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--server", default="http://127.0.0.1:8000")
    ap.add_argument("--out", required=True)
    ap.add_argument("--camera", action="append")
    ap.add_argument("--from", dest="t_from")
    ap.add_argument("--to", dest="t_to")
    ap.add_argument("--edge-id")
    a = ap.parse_args()
    rows = export_sightings(ApiClient(a.server), a.camera, a.t_from, a.t_to, edge_id=a.edge_id)
    save_json(rows, a.out)
    print(f"{len(rows)} sightings -> {a.out}")


if __name__ == "__main__":
    main()
