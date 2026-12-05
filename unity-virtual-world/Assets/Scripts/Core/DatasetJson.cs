// 순수 C# (Newtonsoft) — manifest.json / tracks.json 구조 (contracts §4.1, §4.3). Unity 쪽은 값만 채워 넘김
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace CSE451.Core
{
    public struct CameraInfo
    {
        public string Id, Name;
        public double X, Y, HeightM, YawDeg, PitchDeg, FovDeg;
    }

    public struct PlaceInfo
    {
        public string Name;
        public double X, Y;
        public string[] Aliases;
    }

    public struct PersonInfo
    {
        public string Pid, Role;
        public JObject Attributes;
    }

    public struct TrajPoint
    {
        public double TSec, X, Y;
        public TrajPoint(double t, double x, double y) { TSec = t; X = x; Y = y; }
    }

    public static class DatasetJson
    {
        static double R(double v, int d = 2) => Math.Round(v, d, MidpointRounding.AwayFromZero);

        public static JObject Manifest(ScenarioConfig sc, DatasetClock clock, IList<CameraInfo> cams, IList<PlaceInfo> places,
                                       IList<PersonInfo> persons, MapSpec map)
        {
            var camArr = new JArray();
            foreach (var c in cams)
                camArr.Add(new JObject
                {
                    ["id"] = c.Id, ["name"] = c.Name,
                    ["x"] = R(c.X), ["y"] = R(c.Y), ["height_m"] = R(c.HeightM),
                    ["yaw_deg"] = R(Angles.NormYaw(c.YawDeg), 1), ["pitch_deg"] = R(c.PitchDeg, 1), ["fov_deg"] = R(c.FovDeg, 1),
                    ["video"] = c.Id + ".mp4",
                });
            var placeArr = new JArray();
            foreach (var p in places)
                placeArr.Add(new JObject
                {
                    ["name"] = p.Name, ["x"] = R(p.X), ["y"] = R(p.Y), ["aliases"] = new JArray(p.Aliases ?? new string[0]),
                });
            var personArr = new JArray();
            foreach (var p in persons)
                personArr.Add(new JObject
                {
                    ["pid"] = p.Pid, ["role"] = p.Role ?? "normal",
                    ["attributes"] = p.Attributes != null ? p.Attributes.DeepClone() : new JObject(),
                });
            return new JObject
            {
                ["scenario_id"] = sc.Id,
                ["seed"] = sc.Seed,
                ["start_time"] = clock.StartRaw,
                ["duration_sec"] = sc.DurationSec % 1.0 == 0 ? (JToken)(long)sc.DurationSec : sc.DurationSec,
                ["fps"] = sc.Fps,
                ["resolution"] = new JArray(sc.Width, sc.Height),
                ["cameras"] = camArr,
                ["places"] = placeArr,
                ["persons"] = personArr,
                ["target"] = sc.Target,
                ["target_route"] = new JArray(sc.TargetRoute),   // 추가 필드: 의도한 경로 (평가 참고)
                ["lighting"] = sc.Lighting,                      // 추가 필드
                ["map"] = new JObject
                {
                    ["image"] = "map.png", ["origin_x"] = R(map.OriginX, 3), ["origin_y"] = R(map.OriginY, 3),
                    ["px_per_m"] = map.PxPerM, ["width_px"] = map.WidthPx, ["height_px"] = map.HeightPx,
                },
            };
        }

        // runs[c][p] = 카메라 c에서 인물 p가 기준(vis≥0.3, h≥40)을 만족한 연속 구간(병합 전)
        public static JObject Tracks(DatasetClock clock, IList<string> camIds, IList<string> pids,
                                     Func<int, int, IList<FrameInterval>> rawRuns, IList<IList<TrajPoint>> traj)
        {
            var persons = new JObject();
            for (int p = 0; p < pids.Count; p++)
            {
                var apps = new List<(int fin, string cam, JObject o)>();
                for (int c = 0; c < camIds.Count; c++)
                    foreach (var iv in AppearanceMerger.Merge(rawRuns(c, p), clock.Fps))
                        apps.Add((iv.FIn, camIds[c], new JObject
                        {
                            ["cam"] = camIds[c], ["f_in"] = iv.FIn, ["f_out"] = iv.FOut,
                            ["t_in"] = clock.FrameIso(iv.FIn), ["t_out"] = clock.FrameIso(iv.FOut),
                        }));
                apps.Sort((a, b) => a.fin != b.fin ? a.fin.CompareTo(b.fin) : string.CompareOrdinal(a.cam, b.cam));
                var appArr = new JArray();
                foreach (var a in apps) appArr.Add(a.o);
                var trArr = new JArray();
                if (traj != null && p < traj.Count && traj[p] != null)
                    foreach (var t in traj[p])
                        trArr.Add(new JObject { ["t_sec"] = R(t.TSec, 3), ["x"] = R(t.X), ["y"] = R(t.Y) });
                persons[pids[p]] = new JObject { ["trajectory"] = trArr, ["appearances"] = appArr };
            }
            return new JObject { ["fps"] = clock.Fps, ["persons"] = persons };
        }

        // 정답 동선 = appearances를 t_in 순으로 정렬한 카메라 순서 (연속 중복 제거)
        public static List<string> CameraSequence(JObject tracks, string pid)
        {
            var seq = new List<string>();
            if (!(tracks?["persons"]?[pid]?["appearances"] is JArray arr)) return seq;
            foreach (var a in arr)
            {
                string cam = (string)a["cam"];
                if (seq.Count == 0 || seq[seq.Count - 1] != cam) seq.Add(cam);
            }
            return seq;
        }

        public static void Write(string path, JToken token)
        {
            var dir = Path.GetDirectoryName(path);
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
            File.WriteAllText(path, token.ToString(Formatting.Indented), new UTF8Encoding(false));
        }
    }
}
