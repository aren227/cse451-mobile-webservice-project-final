// 순수 C# (Newtonsoft) — 시나리오 JSON (형식: PIPELINE.md) + 인물 카탈로그 persons.json 파싱
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace CSE451.Core
{
    public struct FloatRange
    {
        public float Min, Max;
        public FloatRange(float min, float max) { Min = min; Max = max; }
        public float Sample(Random r) => Min + (float)r.NextDouble() * (Max - Min);
        public override string ToString() => $"[{Min.ToString(CultureInfo.InvariantCulture)},{Max.ToString(CultureInfo.InvariantCulture)}]";
    }

    public sealed class RouteSpec
    {
        public List<string> Waypoints = new List<string>();
        public float StartSec;          // 이 시각부터 경로 시작 (그 전에는 배회)
        public float? Speed;            // m/s (없으면 역할 기본값)
        public FloatRange? PauseSec;    // 중간 웨이포인트에서 멈추는 시간
        public string After = "wander"; // 경로 끝난 뒤: wander | stay
    }

    public sealed class ScenarioConfig
    {
        public string Id;
        public int Seed;
        public string StartTime;
        public double DurationSec;
        public int Fps = 15;
        public List<string> Persons;    // null = persons.json 전체
        public int? PriorityMax;        // "priority<=N"
        public string Target;
        public List<string> TargetRoute = new List<string>();
        public string Lighting = "day";
        public int Width = 1280, Height = 720;

        // 선택 필드 (없으면 기본값)
        public float? TargetSpeed;                                 // 기본: 0.7~0.9 무작위
        public float TargetStartSec = 0f;
        public FloatRange TargetPauseSec = new FloatRange(3f, 10f);
        public string TargetAfter = "stay";
        public FloatRange WanderSpeed = new FloatRange(1.0f, 1.6f);
        public FloatRange WanderPauseSec = new FloatRange(3f, 10f);
        public float WanderPauseProb = 0.6f;
        public float HardNegativeJitterSec = 60f;                  // 타깃 도착 예정 시각 ± 이 값
        public Dictionary<string, RouteSpec> PersonRoutes = new Dictionary<string, RouteSpec>();
        public bool? Osd;

        public JObject Raw;

        public int TotalFrames => (int)Math.Round(DurationSec * Fps);

        public static ScenarioConfig Parse(string json)
        {
            var o = JsonUtil.ParseObject(json);
            var c = new ScenarioConfig { Raw = o };
            c.Id = Req<string>(o, "id");
            c.Seed = Req<int>(o, "seed");
            c.StartTime = Req<string>(o, "start_time");
            c.DurationSec = Req<double>(o, "duration_sec");
            c.Fps = Opt(o, "fps", 15);
            c.Target = Req<string>(o, "target");
            c.Lighting = Opt(o, "lighting", "day");
            if (c.Fps <= 0) throw new FormatException("fps must be > 0");
            if (c.DurationSec <= 0) throw new FormatException("duration_sec must be > 0");
            if (c.Id.IndexOfAny(new[] { '/', '\\', ':', '.' }) >= 0) throw new FormatException("id에 경로 문자 불가: " + c.Id);

            var p = o["persons"];
            if (p == null || p.Type == JTokenType.Null) c.Persons = null;
            else if (p.Type == JTokenType.String)
            {
                string s = ((string)p).Trim().ToLowerInvariant().Replace(" ", "");
                if (s == "all") c.Persons = null;
                else if (s.StartsWith("priority<="))
                {
                    c.Persons = null;
                    c.PriorityMax = int.Parse(s.Substring("priority<=".Length), CultureInfo.InvariantCulture);
                }
                else throw new FormatException("persons: 배열, \"all\", \"priority<=N\" 중 하나");
            }
            else c.Persons = p.ToObject<List<string>>();

            var tr = o["target_route"];
            if (tr != null && tr.Type == JTokenType.Array) c.TargetRoute = tr.ToObject<List<string>>();

            if (o["resolution"] is JArray res && res.Count == 2)
            {
                c.Width = (int)res[0];
                c.Height = (int)res[1];
            }

            if (o["target_speed"] != null) c.TargetSpeed = (float)o["target_speed"];
            c.TargetStartSec = Opt(o, "target_start_sec", 0f);
            c.TargetPauseSec = Range(o["target_pause_sec"], c.TargetPauseSec);
            c.TargetAfter = Opt(o, "target_after", "stay");
            c.WanderSpeed = Range(o["wander_speed"], c.WanderSpeed);
            c.WanderPauseSec = Range(o["wander_pause_sec"], c.WanderPauseSec);
            c.WanderPauseProb = Opt(o, "wander_pause_prob", c.WanderPauseProb);
            c.HardNegativeJitterSec = Opt(o, "hard_negative_jitter_sec", c.HardNegativeJitterSec);
            if (o["osd"] != null && o["osd"].Type == JTokenType.Boolean) c.Osd = (bool)o["osd"];

            if (o["person_routes"] is JObject pr)
            {
                foreach (var kv in pr)
                {
                    var ro = kv.Value as JObject;
                    if (ro == null) continue;
                    var rs = new RouteSpec
                    {
                        Waypoints = ro["waypoints"]?.ToObject<List<string>>() ?? new List<string>(),
                        StartSec = Opt(ro, "start_sec", 0f),
                        After = Opt(ro, "after", "wander"),
                    };
                    if (ro["speed"] != null) rs.Speed = (float)ro["speed"];
                    if (ro["pause_sec"] != null) rs.PauseSec = Range(ro["pause_sec"], new FloatRange(2, 6));
                    c.PersonRoutes[kv.Key] = rs;
                }
            }
            return c;
        }

        static T Req<T>(JObject o, string key)
        {
            var t = o[key];
            if (t == null || t.Type == JTokenType.Null) throw new FormatException("시나리오 필수 필드 없음: " + key);
            return t.ToObject<T>();
        }

        static T Opt<T>(JObject o, string key, T def)
        {
            var t = o[key];
            if (t == null || t.Type == JTokenType.Null) return def;
            return t.ToObject<T>();
        }

        static FloatRange Range(JToken t, FloatRange def)
        {
            if (t == null || t.Type == JTokenType.Null) return def;
            if (t is JArray a && a.Count == 2) return new FloatRange((float)a[0], (float)a[1]);
            if (t.Type == JTokenType.Float || t.Type == JTokenType.Integer) { float v = (float)t; return new FloatRange(v, v); }
            throw new FormatException("범위 값은 [min, max]: " + t);
        }
    }

    public sealed class PersonEntry
    {
        public string Pid;
        public int Priority;
        public string Role = "normal";
        public JObject Attributes = new JObject();
        public string Attr(string key) => (string)Attributes[key];
        public bool IsTarget => Role == "target";
        public bool IsHardNegative => Role == "hard_negative";
    }

    public sealed class PersonCatalogData
    {
        public readonly List<PersonEntry> Persons = new List<PersonEntry>();
        readonly Dictionary<string, PersonEntry> _byPid = new Dictionary<string, PersonEntry>();

        public static PersonCatalogData Parse(string json)
        {
            var root = JsonUtil.ParseObject(json);
            var arr = root["persons"] as JArray ?? throw new FormatException("persons.json: \"persons\" 배열 없음");
            var cat = new PersonCatalogData();
            foreach (var t in arr)
            {
                var e = new PersonEntry
                {
                    Pid = (string)t["pid"],
                    Priority = t["priority"] != null ? (int)t["priority"] : 1,
                    Role = (string)t["role"] ?? "normal",
                    Attributes = (t["attributes"] as JObject) ?? new JObject(),
                };
                if (string.IsNullOrEmpty(e.Pid)) continue;
                cat.Persons.Add(e);
                cat._byPid[e.Pid] = e;
            }
            return cat;
        }

        public PersonEntry Get(string pid) => _byPid.TryGetValue(pid, out var e) ? e : null;

        // 시나리오의 persons 지정 → 실제 인물 목록 (중복 제거, 타깃 포함 보장)
        public List<PersonEntry> Select(ScenarioConfig sc, Action<string> warn = null)
        {
            var list = new List<PersonEntry>();
            var seen = new HashSet<string>();
            void add(PersonEntry e) { if (e != null && seen.Add(e.Pid)) list.Add(e); }
            if (sc.Persons == null)
            {
                foreach (var e in Persons)
                    if (sc.PriorityMax == null || e.Priority <= sc.PriorityMax.Value) add(e);
            }
            else
            {
                foreach (var pid in sc.Persons)
                {
                    var e = Get(pid);
                    if (e == null) warn?.Invoke("persons.json에 없는 pid: " + pid);
                    add(e);
                }
            }
            if (!seen.Contains(sc.Target))
            {
                var t = Get(sc.Target);
                if (t == null) throw new FormatException("타깃 pid가 persons.json에 없음: " + sc.Target);
                list.Insert(0, t);
                seen.Add(t.Pid);
            }
            return list;
        }
    }

    public static class JsonUtil
    {
        // 날짜처럼 보이는 문자열을 DateTime으로 바꾸지 않음 (start_time 원문 유지)
        public static JObject ParseObject(string json)
        {
            using (var r = new JsonTextReader(new StringReader(json)) { DateParseHandling = DateParseHandling.None, FloatParseHandling = FloatParseHandling.Double })
                return JObject.Load(r);
        }
    }

    public static class StableHash
    {
        // 실행마다 같은 값 (string.GetHashCode는 런타임마다 다를 수 있음)
        public static int Fnv1a(string s)
        {
            unchecked
            {
                uint h = 2166136261;
                foreach (char c in s) { h ^= c; h *= 16777619; }
                return (int)(h & 0x7fffffff);
            }
        }

        public static Random Rng(int seed, string key) => new Random(unchecked(seed * 1000003 + Fnv1a(key)));
    }
}
