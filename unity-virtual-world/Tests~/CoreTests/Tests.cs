using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using CSE451.Core;
using Newtonsoft.Json.Linq;

static class Program
{
    static int pass, fail;

    static void Check(bool cond, string name)
    {
        if (cond) { pass++; Console.WriteLine("  PASS " + name); }
        else { fail++; Console.WriteLine("  FAIL " + name); }
    }
    static void Eq<T>(T got, T want, string name)
    {
        bool ok = EqualityComparer<T>.Default.Equals(got, want);
        if (ok) { pass++; Console.WriteLine($"  PASS {name} = {got}"); }
        else { fail++; Console.WriteLine($"  FAIL {name}: got {got}, want {want}"); }
    }

    static int Main(string[] args)
    {
        Console.WriteLine("== DatasetClock (contracts §1/§4.2: t = start + f/fps, +09:00) ==");
        var clk = new DatasetClock("2026-12-05T14:00:00+09:00", 15);
        Eq(clk.FrameIso(0), "2026-12-05T14:00:00.000+09:00", "f=0");
        Eq(clk.FrameIso(120), "2026-12-05T14:00:08.000+09:00", "f=120 (contract example)");
        Eq(clk.FrameIso(410), "2026-12-05T14:00:27.333+09:00", "f=410 (contract example t_out)");
        Eq(clk.FrameIso(1), "2026-12-05T14:00:00.066+09:00", "f=1 (ms truncation like Python)");
        Eq(clk.FrameIso(9000), "2026-12-05T14:10:00.000+09:00", "f=9000 (600s)");
        Eq(new DatasetClock("2026-12-05T23:59:59+09:00", 15).FrameIso(30), "2026-12-06T00:00:01.000+09:00", "crosses midnight");
        Eq(new DatasetClock("2026-12-05T14:00:00", 15).FrameIso(0), "2026-12-05T14:00:00.000+09:00", "no offset -> +09:00");
        Eq(new DatasetClock("2026-12-05T05:00:00Z", 15).FrameIso(15), "2026-12-05T05:00:01.000+00:00", "Z offset kept");
        Eq(clk.OsdEpochSeconds, new DateTimeOffset(2026, 12, 5, 14, 0, 0, TimeSpan.Zero).ToUnixTimeSeconds(), "OSD epoch = local wall clock as UTC");
        // Python과 비교: datetime + timedelta(seconds=f/fps), isoformat(timespec='milliseconds')
        var pyT = PythonTimes(new[] { 0, 1, 2, 7, 14, 120, 410, 1234, 8999 });
        if (pyT != null)
        {
            var mine = new[] { 0, 1, 2, 7, 14, 120, 410, 1234, 8999 }.Select(f => clk.FrameIso(f)).ToArray();
            Check(pyT.SequenceEqual(mine), "matches Python isoformat for sample frames: " + string.Join(" ", mine.Select(s => s.Substring(17, 6))));
        }

        Console.WriteLine("== AppearanceMerger (contracts §4.3) ==");
        Func<IEnumerable<int>, List<FrameInterval>> run = frames =>
        {
            var m = new AppearanceMerger();
            foreach (var f in frames) m.Add(f);
            return m.Finish(15);
        };
        Eq(string.Join(",", run(Range(120, 410))), "[120,410]", "single run");
        Eq(string.Join(",", run(Range(0, 30).Concat(Range(45, 60)))), "[0,60]", "gap 14 frames (<1s) merged");
        Eq(string.Join(",", run(Range(0, 30).Concat(Range(46, 60)))), "[0,30],[46,60]", "gap 15 frames (=1s) not merged");
        Eq(string.Join(",", run(Range(0, 6))), "", "7 frames (0.47s) dropped");
        Eq(string.Join(",", run(Range(0, 7))), "[0,7]", "8 frames (0.53s) kept");
        Eq(string.Join(",", run(Range(0, 3).Concat(Range(10, 13)))), "[0,13]", "two short pieces merged first, then kept (merge before drop)");
        Eq(string.Join(",", run(Range(0, 100).Concat(Range(200, 203)))), "[0,100]", "short tail dropped after merge");
        Check(AppearanceMerger.Qualifies(0.3, 40) && !AppearanceMerger.Qualifies(0.29, 100) && !AppearanceMerger.Qualifies(1.0, 39), "qualify thresholds vis>=0.3 & h>=40");

        Console.WriteLine("== MapSpec (contracts §4.1) ==");
        var ms = MapSpec.FromCenter(0, 0, 180, 180, 8);
        Eq(ms.WidthPx, 1440, "width_px"); Eq(ms.OriginX, -90.0, "origin_x"); Eq(ms.OriginY, 90.0, "origin_y");
        ms.WorldToPixel(-90, 90, out var px, out var py); Check(px == 0 && py == 0, "top-left world -> (0,0)");
        ms.WorldToPixel(0, 0, out px, out py); Check(px == 720 && py == 720, "center -> (720,720)");
        ms.WorldToPixel(10, 20, out px, out py); Check(px == 800 && py == 560, "east=+px, north=-py");
        ms.PixelToWorld(800, 560, out var wx, out var wy); Check(wx == 10 && wy == 20, "pixel->world inverse");
        Eq(ms.OrthoSize, 90.0, "ortho size"); Check(ms.CenterX == 0 && ms.CenterY == 0, "center");
        var ex = new MapSpec { OriginX = -80, OriginY = 80, PxPerM = 8, WidthPx = 1280, HeightPx = 1280 };
        ex.WorldToPixel(12.5, -40, out px, out py); Check(px == 740 && py == 960, "contract example transform");
        // 정사영 카메라 모델 교차검증: 카메라 중심 (cx, cz), 반높이 S, 화면 (u,v) 좌상단
        var m2 = MapSpec.FromCenter(5, -3, 200, 160, 6.4);
        double S = m2.OrthoSize, A = m2.Aspect;
        double camU(double x) => ((x - m2.CenterX) / (S * A) + 1) / 2 * m2.WidthPx;
        double camV(double y) => (1 - ((y - m2.CenterY) / S + 1) / 2) * m2.HeightPx;
        m2.WorldToPixel(37, 41, out px, out py);
        Check(Math.Abs(px - camU(37)) < 1e-6 && Math.Abs(py - camV(41)) < 1e-6, "MapSpec == orthographic camera projection (non-square)");

        Console.WriteLine("== Angles ==");
        Eq(Angles.YawFromDir(0, 1), 0.0, "yaw +z"); Eq(Angles.YawFromDir(1, 0), 90.0, "yaw +x");
        Eq(Angles.YawFromDir(0, -1), 180.0, "yaw -z"); Eq(Angles.YawFromDir(-1, 0), 270.0, "yaw -x");
        Eq(Angles.NormPitch(30), 30.0, "pitch 30"); Eq(Angles.NormPitch(330), -30.0, "pitch 330 -> -30");
        Eq(Math.Round(Angles.HorizontalFov(62, 16.0 / 9), 1), 93.8, "hfov for vfov 62 @16:9");

        Console.WriteLine("== GtMath bbox / GtJson ==");
        var pts = new List<ScreenPt> { new ScreenPt(100.2, 50.7, true), new ScreenPt(140.6, 200.1, true) };
        Check(GtMath.ComputeBBox(pts, 1280, 720, 0, out var bb) && bb.X1 == 100 && bb.Y1 == 50 && bb.X2 == 141 && bb.Y2 == 201 && !bb.Trunc, "floor/ceil bbox, not truncated");
        pts = new List<ScreenPt> { new ScreenPt(-20, 600, true), new ScreenPt(30, 800, true) };
        Check(GtMath.ComputeBBox(pts, 1280, 720, 0, out bb) && bb.X1 == 0 && bb.Y2 == 719 && bb.Trunc, "clipped to image + trunc");
        pts = new List<ScreenPt> { new ScreenPt(10, 10, false), new ScreenPt(30, 80, true), new ScreenPt(50, 90, true) };
        Check(GtMath.ComputeBBox(pts, 1280, 720, 0, out bb) && bb.Trunc, "point behind camera -> trunc");
        Check(!GtMath.ComputeBBox(new List<ScreenPt> { new ScreenPt(2000, 10, true), new ScreenPt(2100, 90, true) }, 1280, 720, 0, out bb), "fully outside -> no bbox");
        var line = GtJson.Line(120, clk.FrameIso(120), new List<GtObj> { new GtObj { Pid = "P07", Box = new BBoxResult { X1 = 412, Y1 = 120, X2 = 498, Y2 = 356 }, Vis = 0.9166 } });
        Eq(line, "{\"f\":120,\"t\":\"2026-12-05T14:00:08.000+09:00\",\"objs\":[{\"pid\":\"P07\",\"bbox\":[412,120,498,356],\"vis\":0.92,\"trunc\":false}]}", "gt line");
        var jo = JObject.Parse(line);
        Check((int)jo["f"] == 120 && (double)jo["objs"][0]["vis"] == 0.92 && (bool)jo["objs"][0]["trunc"] == false, "gt line parses as JSON");
        Eq(GtJson.Line(0, "x", new List<GtObj>()), "{\"f\":0,\"t\":\"x\",\"objs\":[]}", "empty frame line");
        Eq(GtJson.FormatVis(1.0), "1.0", "vis 1.0"); Eq(GtJson.FormatVis(0.333), "0.33", "vis 0.33"); Eq(GtJson.FormatVis(0.005), "0.01", "vis rounding");

        Console.WriteLine("== GtSampling (static mesh points) ==");
        {
            // 사람 크기 원기둥+구 표면 점 8000개 (생성 AI 메시 정점 흉내)
            var rnd = new Random(5); var xs = new List<float>(); var ys = new List<float>(); var zs = new List<float>();
            for (int i = 0; i < 8000; i++)
            {
                double a = rnd.NextDouble() * Math.PI * 2, y = rnd.NextDouble() * 1.45;
                double r = y < 0.8 ? 0.16 : 0.22;
                if (i % 5 == 0) { double u = rnd.NextDouble() * Math.PI; xs.Add((float)(0.11 * Math.Sin(u) * Math.Cos(a))); ys.Add((float)(1.58 + 0.11 * Math.Cos(u))); zs.Add((float)(0.11 * Math.Sin(u) * Math.Sin(a))); continue; }
                xs.Add((float)(r * Math.Cos(a))); ys.Add((float)y); zs.Add((float)(r * 0.7 * Math.Sin(a)));
            }
            var sel = GtSampling.DecimateToRange(xs, ys, zs, 1.7f, 100, 200, out float cell);
            Check(sel.Count >= 100 && sel.Count <= 200, $"decimated to {sel.Count} points (cell {cell:F3} m)");
            var vis = GtSampling.VisSubset(xs, ys, zs, sel, 1.7f, 20);
            Check(vis.Count >= 12 && vis.Count <= 20 && vis.All(i => i >= 0 && i < sel.Count) && vis.Distinct().Count() == vis.Count, $"vis subset {vis.Count} unique indices into samples");
            double vmin = vis.Min(i => ys[sel[i]]), vmax = vis.Max(i => ys[sel[i]]);
            Check(vmin < 0.35 && vmax > 1.35, $"vis subset spans body height ({vmin:F2}..{vmax:F2} m)");
            var again = GtSampling.DecimateToRange(xs, ys, zs, 1.7f, 100, 200, out _);
            Check(again.SequenceEqual(sel), "deterministic");
            var tiny = GtSampling.DecimateToRange(new List<float> { 0, 1 }, new List<float> { 0, 1 }, new List<float> { 0, 1 }, 1.7f, 100, 200, out _);
            Check(tiny.Count == 2, "few vertices -> keep all");
        }
        Console.WriteLine("== GtSampling extremes (B18: bbox 머리·발·팔 끝) ==");
        {
            // 몸통 점 + 맨 끝에 극값 점(머리 끝·발끝·손끝)을 넣어 "칸마다 첫 점" 솎기에서 빠지게 만듦
            var rnd = new Random(11); var xs = new List<float>(); var ys = new List<float>(); var zs = new List<float>();
            for (int i = 0; i < 6000; i++)
            {
                double a = rnd.NextDouble() * Math.PI * 2, y = 0.02 + rnd.NextDouble() * 1.6;
                xs.Add((float)(0.2 * Math.Cos(a))); ys.Add((float)y); zs.Add((float)(0.12 * Math.Sin(a)));
            }
            // 극값 점은 기존 점과 같은 복셀 칸 안의 가장 바깥에 둔다 → 칸의 첫 점만 남기는 솎기에서는 빠짐
            GtSampling.DecimateToRange(xs, ys, zs, 1.7f, 100, 200, out float cell0);
            float CellEdge(float v) => ((float)Math.Floor(v / cell0) + 1f) * cell0 - 0.001f;
            int jy = ys.IndexOf(ys.Max()), jz = zs.IndexOf(zs.Max()), jx = xs.IndexOf(xs.Max());
            int top = xs.Count; xs.Add(xs[jy]); ys.Add(CellEdge(ys[jy])); zs.Add(zs[jy]);    // 머리 끝
            int toe = xs.Count; xs.Add(xs[jz]); ys.Add(ys[jz]); zs.Add(CellEdge(zs[jz]));    // 발끝 (앞)
            int hand = xs.Count; xs.Add(CellEdge(xs[jx])); ys.Add(ys[jx]); zs.Add(zs[jx]);   // 손끝
            var old = GtSampling.DecimateToRange(xs, ys, zs, 1.7f, 100, 200, out _);
            var sel = GtSampling.SampleWithExtremes(xs, ys, zs, 1.7f, 100, 200);
            float missTop = ys[top] - old.Max(i => ys[i]);
            Check(!old.Contains(top) && !old.Contains(toe) && !old.Contains(hand) && missTop > 0.01f,
                $"voxel-only sampling misses the extremes (the bug): head top short by {missTop * 100:F1} cm (cell {cell0 * 100:F0} cm)");
            Check(sel.Contains(top) && sel.Contains(toe) && sel.Contains(hand), "SampleWithExtremes keeps head top, toe, hand tip");
            Check(sel.Count >= 100 && sel.Count <= 200 && sel.Distinct().Count() == sel.Count, $"sample count {sel.Count} within 100..200, unique");
            // 26방향 각각에서 샘플의 최댓값 = 전체 정점의 최댓값
            bool allDirs = true;
            for (int dx = -1; dx <= 1; dx++) for (int dy = -1; dy <= 1; dy++) for (int dz = -1; dz <= 1; dz++)
            {
                if (dx == 0 && dy == 0 && dz == 0) continue;
                float all = float.MinValue, mine = float.MinValue;
                for (int i = 0; i < xs.Count; i++) all = Math.Max(all, dx * xs[i] + dy * ys[i] + dz * zs[i]);
                foreach (int i in sel) mine = Math.Max(mine, dx * xs[i] + dy * ys[i] + dz * zs[i]);
                if (mine < all) allDirs = false;
            }
            Check(allDirs, "support in all 26 directions equals full mesh (top/bottom/sides exact)");
            var vis = GtSampling.VisSubset(xs, ys, zs, sel, 1.7f, 20);
            Check(vis.Count >= 12 && vis.Count <= 20 && vis.All(i => i >= 0 && i < sel.Count), $"vis subset still {vis.Count} points");
            Check(GtSampling.SampleWithExtremes(xs, ys, zs, 1.7f, 100, 200).SequenceEqual(sel), "deterministic");
        }

        Console.WriteLine("== GtSampling.OccluderRadius (B19: 가림 캡슐 = 몸통 폭·깊이) ==");
        {
            // 타원 기둥 몸통(폭 0.5, 깊이 0.3, 키 1.7) + 무릎 아래 넓은 치마(폭 1.0) + 작은 머리
            var xs = new List<float>(); var ys = new List<float>(); var zs = new List<float>();
            for (int i = 0; i < 400; i++)
            {
                double a = i / 400.0 * Math.PI * 2;
                for (int k = 0; k < 10; k++) { xs.Add((float)(0.25 * Math.Cos(a))); ys.Add(0.3f + k * 0.12f); zs.Add((float)(0.15 * Math.Sin(a))); }
                xs.Add((float)(0.5 * Math.Cos(a))); ys.Add(0.2f); zs.Add((float)(0.5 * Math.Sin(a)));     // 치마 (몸통 높이 밖)
                xs.Add((float)(0.1 * Math.Cos(a))); ys.Add(1.6f); zs.Add((float)(0.1 * Math.Sin(a)));     // 머리
            }
            xs.Add(0); ys.Add(0); zs.Add(0); xs.Add(0); ys.Add(1.7f); zs.Add(0);
            float r = GtSampling.OccluderRadius(xs, ys, zs);
            Check(Math.Abs(r - 0.2f) < 0.01f, $"radius {r:F3} = (width 0.5 + depth 0.3)/4, skirt/head band ignored");
            Check(r > 0.15f, "thicker than old prefab capsule (min(w,d)*0.4 clamped -> 0.15)");
            Eq(GtSampling.OccluderRadius(new List<float>(), new List<float>(), new List<float>()), 0.2f, "no vertices -> default 0.2");
        }

        Console.WriteLine("== HardNegativeTiming (B20: 타깃 예정 시각 ±60초에 경로 첫 지점 도착) ==");
        {
            bool inRange = true;
            foreach (float eta in new[] { 0f, 20f, 59f, 61f, 300f })
                foreach (double u in new[] { 0.0, 0.25, 0.5, 0.75, 1.0 })
                {
                    float a = HardNegativeTiming.ArriveSec(eta, 60f, u);
                    if (a < 0 || a < eta - 60f - 1e-3 || a > eta + 60f + 1e-3) inRange = false;
                }
            Check(inRange, "arrive time always within eta±60 and never before t=0 (no clamped/negative starts)");
            Eq(HardNegativeTiming.ArriveSec(0f, 60f, 0.0), 0f, "eta 0, u=0 -> 0s");
            Eq(HardNegativeTiming.ArriveSec(0f, 60f, 1.0), 60f, "eta 0, u=1 -> 60s");
            Eq(HardNegativeTiming.ArriveSec(300f, 60f, 0.5), 300f, "eta 300, u=0.5 -> 300s");
            // 1차원 시뮬: 시작점에서 20~70m 떨어져 배회(멀어지기도 함)하다가 1초마다 남은 거리로 출발 판단 → 도착 오차
            double worst = 0;
            for (int seed = 0; seed < 50; seed++)
            {
                var rng = new Random(seed);
                float v = 1.0f + (float)rng.NextDouble() * 0.6f, d = 20f + (float)rng.NextDouble() * 50f;
                float target = d / (v * HardNegativeTiming.SpeedFactor) + (float)rng.NextDouble() * 300f; // Spawner처럼 갈 시간이 있는 경우만
                float t = 0;
                while (!HardNegativeTiming.ShouldDepart(t, d, v, target)) { d = Math.Max(0f, d + ((float)rng.NextDouble() * 2f - 0.8f) * v); t += 1f; }
                float actualSpeed = v * (0.93f + (float)rng.NextDouble() * 0.07f); // 코너·회피로 3~7% 느림
                worst = Math.Max(worst, Math.Abs(t + d / actualSpeed - target));
            }
            Check(worst <= 5.0, $"simulated arrival error <= 5s over 50 walkers (worst {worst:F1}s)");
        }

        Console.WriteLine("== persons.json / scenarios ==");
        var cat = PersonCatalogData.Parse(File.ReadAllText(Paths.PersonsJson));
        Eq(cat.Persons.Count, 28, "persons count");
        Eq(cat.Get("P01").Role, "target", "P01 role"); Eq(cat.Get("P01").Attr("carry"), "cane", "P01 carry");
        Eq(cat.Persons.Count(p => p.IsHardNegative), 5, "hard negatives");
        var scenDir = Paths.Scenarios;
        if (Directory.Exists(scenDir))
        {
            foreach (var f in Directory.GetFiles(scenDir, "*.json").OrderBy(x => x))
            {
                try
                {
                    var sc = ScenarioConfig.Parse(File.ReadAllText(f));
                    var sel = cat.Select(sc);
                    var missing = sc.TargetRoute.Where(w => CityLayout.FindWaypoint(w) == null).ToList();
                    var cl = new DatasetClock(sc.StartTime, sc.Fps);
                    Check(missing.Count == 0 && sel.Any(p => p.Pid == sc.Target),
                        $"{Path.GetFileName(f)}: id={sc.Id} seed={sc.Seed} persons={sel.Count} frames={sc.TotalFrames} route={sc.TargetRoute.Count} wps, unknown wps=[{string.Join(",", missing)}], start={cl.FrameIso(0)}");
                }
                catch (Exception e) { Check(false, Path.GetFileName(f) + ": " + e.Message); }
            }
        }
        Check(CityLayout.AllWaypoints().Count >= 20 && CityLayout.AllWaypoints().Count <= 30, $"waypoint count {CityLayout.AllWaypoints().Count} in 20..30");
        Check(CityLayout.AllWaypoints().Select(w => w.Id).Distinct().Count() == CityLayout.AllWaypoints().Count, "waypoint ids unique");
        var aliasAll = CityLayout.Places.SelectMany(p => p.Aliases.Concat(new[] { p.NameKo })).ToList();
        Check(aliasAll.Distinct().Count() == aliasAll.Count, "place names/aliases unique (no ambiguity for parse-alert)");
        Check(CityLayout.Cameras.All(c => c.Height >= 3 && c.Height <= 4 && c.Pitch >= 25 && c.Pitch <= 35 && c.Fov >= 60 && c.Fov <= 65), "camera height/pitch/fov within spec");

        Console.WriteLine("== Camera coverage (pinhole + building occlusion, 0.8 m/s) ==");
        CoverageSim.PrintCameraSummary();
        var s1 = CoverageSim.Run("S1 route", CityLayout.RouteS1Path, 0.8, true);
        Check(s1.Count >= 4, "S1 target passes >= 4 cameras: " + string.Join(" -> ", s1));
        var s2 = CoverageSim.Run("S2 route", CityLayout.RouteS2Path, 0.8, true);
        Check(s2.Count >= 4, "S2 target passes >= 4 cameras: " + string.Join(" -> ", s2));

        Console.WriteLine("== FfmpegWriter (real ffmpeg, frame count + orientation) ==");
        FfmpegTest();

        Console.WriteLine("== Synthetic dataset -> tools/overlay_gt.py --check-only ==");
        var (sok, sout, seq) = SyntheticDataset.Run(Paths.Out);
        foreach (var l in sout.Split('\n')) Console.WriteLine("    | " + l);
        Check(sok, "overlay_gt.py format check exit 0");
        Eq(string.Join(">", seq), "cam01>cam02", "tracks camera sequence for P01");
        var tj = JObject.Parse(File.ReadAllText(Path.Combine(Paths.Out, "TESTDS", "tracks.json")));
        var p7 = (JArray)tj["persons"]["P07"]["appearances"];
        Check(p7.Count == 1, "P07 0.6s occlusion gap merged into one appearance: " + p7.ToString(Newtonsoft.Json.Formatting.None));
        var mj = JsonUtil.ParseObject(File.ReadAllText(Path.Combine(Paths.Out, "TESTDS", "manifest.json")));
        Check((string)mj["start_time"] == "2026-12-05T14:00:00+09:00", "manifest start_time kept verbatim: " + (string)mj["start_time"]);
        Check((string)mj["cameras"][0]["name"] == "중앙공원 입구" && (int)mj["duration_sec"] == 20 && mj["places"].Count() == 12 && (string)mj["persons"][0]["role"] == "target",
            "manifest: korean names, int duration, 12 places, roles");
        Console.WriteLine("    manifest cameras[0]: " + mj["cameras"][0].ToString(Newtonsoft.Json.Formatting.None));

        Console.WriteLine($"\nRESULT: {pass} passed, {fail} failed");
        return fail == 0 ? 0 : 1;
    }

    static IEnumerable<int> Range(int a, int b) => Enumerable.Range(a, b - a + 1);

    static string[] PythonTimes(int[] frames)
    {
        try
        {
            string code = "import datetime as d,sys\ns=d.datetime.fromisoformat('2026-12-05T14:00:00+09:00')\n" +
                          "for f in [" + string.Join(",", frames) + "]: print((s+d.timedelta(seconds=f/15)).isoformat(timespec='milliseconds'))";
            var psi = new ProcessStartInfo("python3", "-I -c \"" + code.Replace("\"", "\\\"") + "\"") { RedirectStandardOutput = true, UseShellExecute = false };
            using var p = Process.Start(psi);
            var o = p.StandardOutput.ReadToEnd(); p.WaitForExit();
            return o.Split('\n', StringSplitOptions.RemoveEmptyEntries);
        }
        catch { return null; }
    }

    static void FfmpegTest()
    {
        string dir = Path.Combine(Paths.Out, "ffmpeg_test");
        if (Directory.Exists(dir)) Directory.Delete(dir, true);
        Directory.CreateDirectory(dir);
        int w = 320, h = 180, n = 47;
        Eq(FfmpegWriter.ProbeMajorVersion(Paths.Ffmpeg) >= 7, true, "ffmpeg major >= 7 (-/vf supported)");
        foreach (bool vflip in new[] { true, false })
        {
            string outp = Path.Combine(dir, vflip ? "flip.mp4" : "noflip.mp4");
            var o = new FfmpegOptions
            {
                OutputPath = outp, WorkDir = Path.Combine(dir, "logs"), Tag = vflip ? "camF" : "camN",
                Width = w, Height = h, Fps = 15, VFlip = vflip, Osd = true, OsdTitle = "CAM01 중앙공원 입구",
                OsdEpochSeconds = new DatasetClock("2026-12-05T14:00:00+09:00", 15).OsdEpochSeconds, OsdFontSize = 12,
            };
            var wr = new FfmpegWriter(o, s => Console.WriteLine("    log: " + s));
            wr.Start();
            // 버퍼 행 0 = 빨강, 마지막 행 = 파랑 (나머지 회색). 프레임은 일부러 순서를 섞어 제출
            var order = Enumerable.Range(0, n).ToList();
            for (int i = 0; i + 1 < order.Count; i += 3) (order[i], order[i + 1]) = (order[i + 1], order[i]);
            foreach (int f in order)
            {
                var b = wr.Rent();
                for (int y = 0; y < h; y++)
                    for (int x = 0; x < w; x++)
                    {
                        int k = (y * w + x) * 4;
                        byte r = 128, g = 128, bl = 128;
                        if (y < 20) { r = 255; g = 0; bl = 0; }
                        else if (y >= h - 20) { r = 0; g = 0; bl = 255; }
                        b[k] = r; b[k + 1] = g; b[k + 2] = bl; b[k + 3] = 255;
                    }
                wr.Submit(f, b);
            }
            bool ok = wr.Finish();
            Check(ok && wr.FramesWritten == n, $"vflip={vflip}: finish ok={ok}, written={wr.FramesWritten}/{n}, err={wr.Error}");
            var probe = Run(Paths.Ffprobe, $"-v error -count_frames -select_streams v:0 -show_entries stream=nb_read_frames,r_frame_rate,pix_fmt,codec_name,width,height -of csv=p=0 {outp}");
            Check(probe.Trim() == $"h264,{w},{h},yuv420p,15/1,{n}", $"ffprobe: {probe.Trim()}");
            // 맨 아래 행 픽셀 (OSD 없는 쪽) 색 확인
            var px = Run("/bin/sh", $"-c \"{Paths.Ffmpeg} -v error -i {outp} -frames:v 1 -vf crop=2:2:{w / 2}:{h - 6} -f rawvideo -pix_fmt rgb24 - | xxd -p\"").Trim();
            int R = Convert.ToInt32(px.Substring(0, 2), 16), B = Convert.ToInt32(px.Substring(4, 2), 16);
            if (vflip) Check(R > 180 && B < 80, $"vflip: buffer row0 (red) ends at bottom of video (rgb={px})");
            else Check(B > 180 && R < 80, $"no flip: buffer last row (blue) at bottom of video (rgb={px})");
        }
        Run(Paths.Ffmpeg, $"-y -v error -ss 1 -i {dir}/noflip.mp4 -frames:v 1 {dir}/noflip_frame.png");
        // contracts §4.2: B-프레임 없음, 키프레임 간격 2*fps
        var bf = Run(Paths.Ffprobe, $"-v error -select_streams v:0 -show_entries stream=has_b_frames -of csv=p=0 {dir}/noflip.mp4").Trim();
        Eq(bf, "0", "has_b_frames (-bf 0)");
        var kf = Run(Paths.Ffprobe, $"-v error -select_streams v:0 -skip_frame nokey -show_entries frame=pts -of csv=p=0 {dir}/noflip.mp4").Trim().Split('\n').Length;
        Eq(kf, 2, "keyframes in 47 frames with -g 30 (frames 0 and 30)");
        Console.WriteLine("    args: " + File.ReadAllLines(Path.Combine(dir, "logs", "camN_ffmpeg.log"))[0]);
    }

    static string Run(string exe, string args)
    {
        var psi = new ProcessStartInfo(exe, args) { RedirectStandardOutput = true, RedirectStandardError = true, UseShellExecute = false };
        using var p = Process.Start(psi);
        var o = p.StandardOutput.ReadToEnd(); var e = p.StandardError.ReadToEnd(); p.WaitForExit();
        return o + (p.ExitCode != 0 ? e : "");
    }
}
