// 순수 C# — 정적 메시 GT용 점 샘플링: 정점을 복셀 격자로 솎아 고르게 100~200개 + 극값 정점 (bbox), 그중 ~20개 (가시율 레이캐스트)
// + 가림 판정 캡슐 반지름
using System;
using System.Collections.Generic;

namespace CSE451.Core
{
    public static class GtSampling
    {
        // 격자 칸마다 첫 점 하나 (입력 순서 유지 → 결정적)
        public static List<int> VoxelDecimate(IList<float> xs, IList<float> ys, IList<float> zs, float cell)
        {
            var keep = new List<int>();
            if (cell <= 0) { for (int i = 0; i < xs.Count; i++) keep.Add(i); return keep; }
            var seen = new HashSet<long>();
            for (int i = 0; i < xs.Count; i++)
            {
                long kx = (long)Math.Floor(xs[i] / cell) + 100000, ky = (long)Math.Floor(ys[i] / cell) + 100000, kz = (long)Math.Floor(zs[i] / cell) + 100000;
                long key = (kx * 200003L + ky) * 200003L + kz;
                if (seen.Add(key)) keep.Add(i);
            }
            return keep;
        }

        // 개수가 [minCount, maxCount] 안에 들도록 격자 크기를 조절 (키 기준 시작값 height/12)
        public static List<int> DecimateToRange(IList<float> xs, IList<float> ys, IList<float> zs, float height, int minCount, int maxCount, out float cellUsed)
        {
            float cell = Math.Max(0.02f, height / 12f);
            List<int> best = VoxelDecimate(xs, ys, zs, cell);
            for (int it = 0; it < 8 && (best.Count > maxCount || (best.Count < minCount && best.Count < xs.Count)); it++)
            {
                cell *= best.Count > maxCount ? 1.3f : 0.75f;
                best = VoxelDecimate(xs, ys, zs, cell);
            }
            if (best.Count > maxCount) best = Stride(best, maxCount);
            cellUsed = cell;
            return best;
        }

        // bbox용 샘플 = 복셀 솎기 + 26방향 극값 정점 (합계 maxCount 이하)
        // 복셀은 칸마다 첫 정점만 남겨 머리 끝·발끝·팔 끝을 놓칠 수 있다 → 극값을 항상 넣어 bbox가 짧아지지 않게
        public static List<int> SampleWithExtremes(IList<float> xs, IList<float> ys, IList<float> zs, float height, int minCount, int maxCount)
        {
            var ext = ExtremeVertices(xs, ys, zs);
            var sel = DecimateToRange(xs, ys, zs, height, minCount, Math.Max(1, maxCount - ext.Count), out _);
            foreach (int i in ext) if (!sel.Contains(i)) sel.Add(i);
            return sel;
        }

        // 26방향(축별 최소·최대 6개 + 대각선 20개)으로 가장 멀리 나간 정점 번호 (중복 제거)
        public static List<int> ExtremeVertices(IList<float> xs, IList<float> ys, IList<float> zs)
        {
            var o = new List<int>();
            if (xs.Count == 0) return o;
            for (int dx = -1; dx <= 1; dx++)
                for (int dy = -1; dy <= 1; dy++)
                    for (int dz = -1; dz <= 1; dz++)
                    {
                        if (dx == 0 && dy == 0 && dz == 0) continue;
                        int best = 0;
                        float bestV = float.MinValue;
                        for (int i = 0; i < xs.Count; i++)
                        {
                            float v = dx * xs[i] + dy * ys[i] + dz * zs[i];
                            if (v > bestV) { bestV = v; best = i; }
                        }
                        if (!o.Contains(best)) o.Add(best);
                    }
            return o;
        }

        // 가림 판정 캡슐 반지름: 키의 35~85% 높이(몸통·팔) 정점의 가로 폭과 깊이 평균의 절반
        // = 정면(폭)·측면(깊이) 실루엣의 중간 굵기. 다리·머리는 더 가늘지만 캡슐 양 끝 반구가 줄여 줌
        public static float OccluderRadius(IList<float> xs, IList<float> ys, IList<float> zs)
        {
            if (ys.Count == 0) return 0.2f;
            float minY = float.MaxValue, maxY = float.MinValue;
            foreach (var y in ys) { minY = Math.Min(minY, y); maxY = Math.Max(maxY, y); }
            float lo = minY + 0.35f * (maxY - minY), hi = minY + 0.85f * (maxY - minY);
            float x0 = float.MaxValue, x1 = float.MinValue, z0 = float.MaxValue, z1 = float.MinValue;
            for (int i = 0; i < ys.Count; i++)
            {
                if (ys[i] < lo || ys[i] > hi) continue;
                x0 = Math.Min(x0, xs[i]); x1 = Math.Max(x1, xs[i]);
                z0 = Math.Min(z0, zs[i]); z1 = Math.Max(z1, zs[i]);
            }
            if (x0 > x1) return 0.2f;
            float r = ((x1 - x0) + (z1 - z0)) / 4f;
            return Math.Max(0.1f, Math.Min(0.4f, r));
        }

        // 고르게 n개 고르기
        public static List<int> Stride(IList<int> idx, int n)
        {
            var o = new List<int>();
            if (n <= 0 || idx.Count == 0) return o;
            if (idx.Count <= n) { o.AddRange(idx); return o; }
            for (int k = 0; k < n; k++) o.Add(idx[(int)((long)k * idx.Count / n)]);
            return o;
        }

        // 샘플(sel) 중에서 가시율용 부분집합: 더 큰 격자(height/5)로 다시 솎고 target개로 맞춤 → sel 안의 위치(0..sel.Count-1)
        public static List<int> VisSubset(IList<float> xs, IList<float> ys, IList<float> zs, IList<int> sel, float height, int target)
        {
            var sx = new List<float>(); var sy = new List<float>(); var sz = new List<float>();
            foreach (var i in sel) { sx.Add(xs[i]); sy.Add(ys[i]); sz.Add(zs[i]); }
            var coarse = DecimateToRange(sx, sy, sz, height * 12f / 5f, Math.Min(target, sel.Count), target + 4, out _);
            return Stride(coarse, target);
        }
    }
}
