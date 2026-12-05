// 오프라인 카메라 커버리지 시뮬레이션: 핀홀 투영 + 건물 AABB 가림으로
// 예시 경로(S1/S2)를 0.8 m/s로 걸을 때 어느 카메라에 몇 초 잡히는지 계산
using System;
using System.Collections.Generic;
using System.Linq;
using CSE451.Core;

static class CoverageSim
{
    struct V3 { public double x, y, z; public V3(double a, double b, double c) { x = a; y = b; z = c; }
        public static V3 operator -(V3 a, V3 b) => new V3(a.x - b.x, a.y - b.y, a.z - b.z);
        public static V3 operator +(V3 a, V3 b) => new V3(a.x + b.x, a.y + b.y, a.z + b.z);
        public static V3 operator *(V3 a, double s) => new V3(a.x * s, a.y * s, a.z * s);
        public double Dot(V3 o) => x * o.x + y * o.y + z * o.z;
        public static V3 Cross(V3 a, V3 b) => new V3(a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x);
        public double Len => Math.Sqrt(Dot(this)); }

    const int W = 1280, H = 720;

    static bool Project(CityLayout.CameraDef c, V3 p, out double u, out double v, out double depth)
    {
        double yaw = c.Yaw * Math.PI / 180, pit = c.Pitch * Math.PI / 180;
        var f = new V3(Math.Sin(yaw) * Math.Cos(pit), -Math.Sin(pit), Math.Cos(yaw) * Math.Cos(pit));
        var r = new V3(Math.Cos(yaw), 0, -Math.Sin(yaw));
        var up = V3.Cross(f, r);
        var d = p - new V3(c.X, c.Height, c.Z);
        depth = d.Dot(f);
        double fp = (H / 2.0) / Math.Tan(c.Fov * Math.PI / 360);
        u = W / 2.0 + fp * d.Dot(r) / depth;
        v = H / 2.0 - fp * d.Dot(up) / depth;
        return depth > 0.2;
    }

    static bool SegHitsBox(V3 a, V3 b, CityLayout.BuildingDef bd)
    {
        double[] mn = { bd.CX - bd.SX / 2, 0, bd.CZ - bd.SZ / 2 }, mx = { bd.CX + bd.SX / 2, bd.Height, bd.CZ + bd.SZ / 2 };
        double[] o = { a.x, a.y, a.z }, dd = { b.x - a.x, b.y - a.y, b.z - a.z };
        double t0 = 0, t1 = 1;
        for (int i = 0; i < 3; i++)
        {
            if (Math.Abs(dd[i]) < 1e-9) { if (o[i] < mn[i] || o[i] > mx[i]) return false; continue; }
            double ta = (mn[i] - o[i]) / dd[i], tb = (mx[i] - o[i]) / dd[i];
            if (ta > tb) (ta, tb) = (tb, ta);
            t0 = Math.Max(t0, ta); t1 = Math.Min(t1, tb);
            if (t0 > t1) return false;
        }
        return true;
    }

    // 한 사람(높이 1.7m, 7개 점)이 카메라에 기록될 조건: bbox 높이 ≥ 40, vis ≥ 0.3
    static bool Seen(CityLayout.CameraDef c, double x, double z, List<CityLayout.BuildingDef> blds, out double hpx, out double vis)
    {
        double g = CityLayout.CurbH;
        double[] hs = { 0.08, 0.5, 0.9, 1.2, 1.45, 1.62, 1.75 };
        var pts = new List<ScreenPt>(); int ok = 0;
        foreach (var h in hs)
        {
            var p = new V3(x, g + h, z);
            bool front = Project(c, p, out double u, out double v, out _);
            var sp = new ScreenPt(u, v, front);
            pts.Add(sp);
            if (GtMath.InImage(sp, W, H))
            {
                var cam = new V3(c.X, c.Height, c.Z);
                bool occ = blds.Any(b => SegHitsBox(cam, p, b));
                if (!occ) ok++;
            }
        }
        vis = ok / (double)hs.Length;
        hpx = 0;
        if (!GtMath.ComputeBBox(pts, W, H, 4, out var bb)) return false;
        hpx = bb.Height;
        return AppearanceMerger.Qualifies(vis, bb.Height);
    }

    public static List<string> Run(string name, float[][] path, double speed, bool verbose)
    {
        var blds = CityLayout.Buildings(); blds.AddRange(CityLayout.Vehicles());
        int fps = 15;
        // 경로를 프레임 단위로 샘플
        var samples = new List<(double x, double z)>();
        for (int i = 0; i + 1 < path.Length; i++)
        {
            double ax = path[i][0], az = path[i][1], bx = path[i + 1][0], bz = path[i + 1][1];
            double len = Math.Sqrt((bx - ax) * (bx - ax) + (bz - az) * (bz - az));
            int n = Math.Max(1, (int)(len / speed * fps));
            for (int k = 0; k < n; k++) samples.Add((ax + (bx - ax) * k / n, az + (bz - az) * k / n));
        }
        var result = new List<(string cam, int fin, int fout)>();
        foreach (var c in CityLayout.Cameras)
        {
            var m = new AppearanceMerger();
            for (int f = 0; f < samples.Count; f++)
                if (Seen(c, samples[f].x, samples[f].z, blds, out _, out _)) m.Add(f);
            foreach (var iv in m.Finish(fps)) result.Add((c.Id, iv.FIn, iv.FOut));
        }
        result.Sort((a, b) => a.fin.CompareTo(b.fin));
        if (verbose)
        {
            Console.WriteLine($"  [{name}] {samples.Count / (double)fps:F0}s walk at {speed} m/s");
            foreach (var r in result)
                Console.WriteLine($"    {r.cam}: {r.fin / (double)fps,6:F1}s ~ {r.fout / (double)fps,6:F1}s  ({(r.fout - r.fin + 1) / (double)fps:F1}s)");
            // 어떤 카메라에도 안 잡히는 구간(사각지대) 합계
            var covered = new bool[samples.Count];
            foreach (var r in result) for (int f = r.fin; f <= r.fout; f++) covered[f] = true;
            Console.WriteLine($"    blind time: {covered.Count(b => !b) / (double)fps:F0}s of {samples.Count / (double)fps:F0}s");
        }
        var seq = new List<string>();
        foreach (var r in result) if (seq.Count == 0 || seq[seq.Count - 1] != r.cam) seq.Add(r.cam);
        return seq;
    }

    // 카메라별 지면 가시 범위 요약 (40px 기준 최대 거리)
    public static void PrintCameraSummary()
    {
        foreach (var c in CityLayout.Cameras)
        {
            double fp = (H / 2.0) / Math.Tan(c.Fov * Math.PI / 360);
            double dmax = fp * 1.7 / 40;
            Console.WriteLine($"    {c.Id} {c.NameKo,-12} pos=({c.X},{c.Z}) h={c.Height} yaw={c.Yaw:F1} pitch={c.Pitch} vfov={c.Fov} hfov={Angles.HorizontalFov(c.Fov, 16.0 / 9):F1} range40px≈{dmax:F0}m");
        }
    }
}
