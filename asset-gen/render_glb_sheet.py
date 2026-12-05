"""GLB 인물 모델 QC 시트: 정면/측면/후면 단순 렌더(페인터 알고리즘, 면 중심 텍스처 색).

usage: python render_sheet.py <out.png> <a.glb> <b.glb> ...
"""
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import trimesh
from matplotlib.collections import PolyCollection


def load(path):
    scene = trimesh.load(path, force="scene")
    meshes = []
    for name, geom in scene.geometry.items():
        # 노드 변환 적용
        for node in scene.graph.geometry_nodes.get(name, [None]):
            g = geom.copy()
            if node is not None:
                T, _ = scene.graph[node]
                g.apply_transform(T)
            meshes.append(g)
    return meshes


def face_colors(mesh):
    n = len(mesh.faces)
    vis = mesh.visual
    try:
        if hasattr(vis, "uv") and vis.uv is not None and vis.material is not None:
            img = getattr(vis.material, "baseColorTexture", None) or getattr(vis.material, "image", None)
            if img is not None:
                tex = np.asarray(img.convert("RGB")) / 255.0
                H, W = tex.shape[:2]
                uv = vis.uv[mesh.faces].mean(axis=1)
                u = np.clip((uv[:, 0] % 1.0) * (W - 1), 0, W - 1).astype(int)
                v = np.clip((1 - (uv[:, 1] % 1.0)) * (H - 1), 0, H - 1).astype(int)
                c = tex[v, u]
                base = getattr(vis.material, "baseColorFactor", None)
                if base is not None:
                    c = c * (np.asarray(base[:3]) / (255.0 if np.max(base) > 1 else 1.0))
                return c
    except Exception:
        pass
    try:
        return vis.to_color().face_colors[:, :3] / 255.0
    except Exception:
        return np.full((n, 3), 0.7)


def render(ax, meshes, view):
    polys, cols, depth = [], [], []
    for m in meshes:
        V, F = m.vertices, m.faces
        fc = face_colors(m)
        if view == "front":   # +z에서 -z 방향으로 봄
            P, D = V[:, [0, 1]], V[:, 2]
        elif view == "back":
            P, D = np.c_[-V[:, 0], V[:, 1]], -V[:, 2]
        else:                 # side: +x에서 봄
            P, D = np.c_[-V[:, 2], V[:, 1]], V[:, 0]
        tri = P[F]
        # 간단한 조명: 면 법선과 시선 방향
        nrm = m.face_normals
        vdir = {"front": [0, 0, 1], "back": [0, 0, -1], "side": [1, 0, 0]}[view]
        shade = np.clip(nrm @ np.array(vdir), 0, 1) * 0.6 + 0.4
        polys.append(tri)
        cols.append(np.clip(fc * shade[:, None], 0, 1))
        depth.append(D[F].mean(axis=1))
    tri = np.concatenate(polys); col = np.concatenate(cols); d = np.concatenate(depth)
    order = np.argsort(d)
    ax.add_collection(PolyCollection(tri[order], facecolors=col[order], edgecolors="none"))
    lo, hi = tri.reshape(-1, 2).min(0), tri.reshape(-1, 2).max(0)
    pad = (hi - lo).max() * 0.05
    ax.set_xlim(lo[0] - pad, hi[0] + pad); ax.set_ylim(lo[1] - pad, hi[1] + pad)
    ax.set_aspect("equal"); ax.axis("off")


def main():
    out, files = sys.argv[1], sys.argv[2:]
    fig, axes = plt.subplots(len(files), 3, figsize=(6.6, 3.0 * len(files)))
    for i, f in enumerate(files):
        meshes = load(f)
        V = np.concatenate([m.vertices for m in meshes])
        nf = sum(len(m.faces) for m in meshes)
        ext = V.max(0) - V.min(0)
        for j, view in enumerate(["front", "side", "back"]):
            render(axes[i, j], meshes, view)
        axes[i, 0].set_title(f"#{i+1} {Path(f).stem[:12]}  tris {nf//1000}k  ext {ext.round(2)}", fontsize=7, loc="left")
        print(f"#{i+1}\t{Path(f).name}\ttris={nf}\textent(xyz)={ext.round(3)}\tymin={V[:,1].min():.3f}")
    plt.tight_layout()
    fig.savefig(out, dpi=110)


if __name__ == "__main__":
    main()
