// Unity 없이 같은 Core 코드(GtJson, GtMath, AppearanceMerger, DatasetJson, FfmpegWriter)로
// 작은 데이터셋을 만들어 tools/overlay_gt.py --check-only 형식 검사를 통과하는지 확인
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using CSE451.Core;
using Newtonsoft.Json.Linq;

static class SyntheticDataset
{
    public static (bool ok, string output, List<string> seq) Run(string root)
    {
        string ds = Path.Combine(root, "TESTDS");
        if (Directory.Exists(ds)) Directory.Delete(ds, true);
        Directory.CreateDirectory(Path.Combine(ds, "gt"));
        string scJson = "{\"id\":\"TESTDS\",\"seed\":3,\"start_time\":\"2026-12-05T14:00:00+09:00\",\"duration_sec\":20,\"fps\":15," +
                        "\"persons\":[\"P01\",\"P07\"],\"target\":\"P01\",\"target_route\":[\"park_center\",\"park_gate\"],\"resolution\":[640,360]}";
        var sc = ScenarioConfig.Parse(scJson);
        var clock = new DatasetClock(sc.StartTime, sc.Fps);
        int W = sc.Width, H = sc.Height, N = sc.TotalFrames;
        var cams = new[] { "cam01", "cam02" };
        var pids = new[] { "P01", "P07" };
        var merges = new AppearanceMerger[2, 2];
        for (int c = 0; c < 2; c++) for (int p = 0; p < 2; p++) merges[c, p] = new AppearanceMerger();
        var traj = new List<IList<TrajPoint>> { new List<TrajPoint>(), new List<TrajPoint>() };

        var writers = new List<FfmpegWriter>();
        var gtw = new List<StreamWriter>();
        for (int c = 0; c < 2; c++)
        {
            var w = new FfmpegWriter(new FfmpegOptions
            {
                OutputPath = Path.Combine(ds, cams[c] + ".mp4"), WorkDir = Path.Combine(ds, "logs"), Tag = cams[c],
                Width = W, Height = H, Fps = sc.Fps, VFlip = false, Osd = true, OsdTitle = cams[c].ToUpper() + " 테스트",
                OsdEpochSeconds = clock.OsdEpochSeconds, OsdFontSize = 14,
            });
            w.Start();
            writers.Add(w);
            gtw.Add(new StreamWriter(Path.Combine(ds, "gt", cams[c] + ".jsonl"), false, new System.Text.UTF8Encoding(false)) { NewLine = "\n" });
        }
        for (int f = 0; f < N; f++)
        {
            for (int c = 0; c < 2; c++)
            {
                var objs = new List<GtObj>();
                var buf = writers[c].Rent();
                for (int i = 0; i < buf.Length; i += 4) { buf[i] = 90; buf[i + 1] = 100; buf[i + 2] = 90; buf[i + 3] = 255; }
                for (int p = 0; p < 2; p++)
                {
                    // P01: cam01에서 0~6초, cam02에서 10~16초 지나감 / P07: cam01에서 3~5초, 중간에 0.6초 가림
                    double t = f / (double)sc.Fps;
                    double t0 = p == 0 ? (c == 0 ? 0 : 10) : (c == 0 ? 3 : 99), dur = p == 0 ? 6 : 2;
                    if (t < t0 || t > t0 + dur) continue;
                    double u = (t - t0) / dur;
                    double cx = -40 + u * (W + 80), top = 80 + p * 20, h = 150 - p * 30, wpx = h * 0.38;
                    var pts = new List<ScreenPt> { new ScreenPt(cx - wpx / 2, top, true), new ScreenPt(cx + wpx / 2, top + h, true) };
                    if (!GtMath.ComputeBBox(pts, W, H, 0, out var bb)) continue;
                    double vis = (p == 1 && t > 3.8 && t < 4.4) ? 0.1 : (bb.Trunc ? 0.6 : 0.95);
                    if (bb.Height < 40) continue;
                    objs.Add(new GtObj { Pid = pids[p], Box = bb, Vis = vis });
                    if (AppearanceMerger.Qualifies(Math.Round(vis, 2), bb.Height)) merges[c, p].Add(f);
                    // 영상에 사람 대신 색 상자
                    for (int y = bb.Y1; y < bb.Y2; y++)
                        for (int x = bb.X1; x < bb.X2; x++)
                        {
                            int k = (y * W + x) * 4;
                            buf[k] = (byte)(p == 0 ? 128 : 230); buf[k + 1] = (byte)(p == 0 ? 128 : 120); buf[k + 2] = (byte)(p == 0 ? 130 : 160);
                        }
                }
                writers[c].Submit(f, buf);
                gtw[c].WriteLine(GtJson.Line(f, clock.FrameIso(f), objs));
            }
            if (f % sc.Fps == 0)
                for (int p = 0; p < 2; p++) traj[p].Add(new TrajPoint(f / (double)sc.Fps, p * 3.0 + f * 0.05, -48 + f * 0.01));
        }
        foreach (var w in writers) w.Finish();
        foreach (var g in gtw) g.Dispose();
        var tracks = DatasetJson.Tracks(clock, cams, pids, (c, p) => merges[c, p].RawRuns, traj);
        DatasetJson.Write(Path.Combine(ds, "tracks.json"), tracks);
        var cat = PersonCatalogData.Parse(File.ReadAllText(Paths.PersonsJson));
        var manifest = DatasetJson.Manifest(sc, clock,
            CityLayout.Cameras.Take(2).Select(c => new CameraInfo { Id = c.Id, Name = c.NameKo, X = c.X, Y = c.Z, HeightM = c.Height, YawDeg = c.Yaw, PitchDeg = c.Pitch, FovDeg = c.Fov }).ToList(),
            CityLayout.Places.Select(p => new PlaceInfo { Name = p.NameKo, X = p.X, Y = p.Z, Aliases = p.Aliases }).ToList(),
            pids.Select(pid => new PersonInfo { Pid = pid, Role = cat.Get(pid).Role, Attributes = cat.Get(pid).Attributes }).ToList(),
            MapSpec.FromCenter(0, 0, 180, 180, 8));
        DatasetJson.Write(Path.Combine(ds, "manifest.json"), manifest);

        var psi = new ProcessStartInfo(Paths.Python, $"{Paths.OverlayGt} --dataset {ds} --all --check-only")
        { RedirectStandardOutput = true, RedirectStandardError = true, UseShellExecute = false };
        using var pr = Process.Start(psi);
        string o = pr.StandardOutput.ReadToEnd() + pr.StandardError.ReadToEnd();
        pr.WaitForExit();
        return (pr.ExitCode == 0, o.Trim(), DatasetJson.CameraSequence(tracks, "P01"));
    }
}
