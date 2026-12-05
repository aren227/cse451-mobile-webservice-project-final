// 순수 C# — tracks.json appearances 규칙 (contracts §4.3)
// vis ≥ 0.3 && bbox 높이 ≥ 40px 프레임의 연속 구간 → 1초 미만 끊김은 이어 붙임 → 0.5초 미만 구간은 버림
using System.Collections.Generic;

namespace CSE451.Core
{
    public struct FrameInterval
    {
        public int FIn, FOut; // 양끝 포함
        public FrameInterval(int fin, int fout) { FIn = fin; FOut = fout; }
        public int Length => FOut - FIn + 1;
        public override string ToString() => $"[{FIn},{FOut}]";
    }

    public sealed class AppearanceMerger
    {
        public const double MinVis = 0.3;
        public const int MinHeightPx = 40;

        readonly List<FrameInterval> _runs = new List<FrameInterval>();
        int _last = int.MinValue;

        public static bool Qualifies(double vis, int bboxHeightPx) => vis >= MinVis && bboxHeightPx >= MinHeightPx;

        // 프레임은 오름차순으로 들어와야 함 (같은 프레임 중복은 무시)
        public void Add(int frame)
        {
            if (frame <= _last) return;
            if (_runs.Count > 0 && frame == _last + 1)
            {
                var r = _runs[_runs.Count - 1];
                r.FOut = frame;
                _runs[_runs.Count - 1] = r;
            }
            else _runs.Add(new FrameInterval(frame, frame));
            _last = frame;
        }

        public IList<FrameInterval> RawRuns => _runs;

        public List<FrameInterval> Finish(int fps) => Merge(_runs, fps);

        // 끊김(빠진 프레임 수)/fps < 1.0 이면 병합, 길이(프레임 수)/fps < 0.5 이면 버림
        public static List<FrameInterval> Merge(IList<FrameInterval> runs, int fps)
        {
            var merged = new List<FrameInterval>();
            foreach (var r in runs)
            {
                if (merged.Count > 0)
                {
                    var p = merged[merged.Count - 1];
                    int gap = r.FIn - p.FOut - 1;
                    if (gap < fps) // gap/fps < 1.0
                    {
                        if (r.FOut > p.FOut) p.FOut = r.FOut;
                        merged[merged.Count - 1] = p;
                        continue;
                    }
                }
                merged.Add(r);
            }
            var outList = new List<FrameInterval>();
            foreach (var m in merged)
                if (m.Length * 2 >= fps) outList.Add(m); // length/fps >= 0.5
            return outList;
        }
    }
}
