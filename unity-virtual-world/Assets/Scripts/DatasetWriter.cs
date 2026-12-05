// manifest.json / map.png 쓰기 + 경로 유틸 + 조명 프리셋
using System.Collections.Generic;
using System.IO;
using System.Text;
using CSE451.Core;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace CSE451
{
    public static class ProjectPaths
    {
        // Unity 프로젝트 폴더 (Assets의 부모)
        public static string ProjectDir => Path.GetFullPath(Path.Combine(Application.dataPath, ".."));

        public static string Resolve(string p) =>
            string.IsNullOrEmpty(p) ? null : (Path.IsPathRooted(p) ? Path.GetFullPath(p) : Path.GetFullPath(Path.Combine(ProjectDir, p)));
    }

    public static class DatasetWriter
    {
        public static void WriteJson(string path, JToken token) => DatasetJson.Write(path, token);

        // Unity 객체 → 순수 데이터 → DatasetJson.Manifest
        public static JObject BuildManifest(ScenarioConfig sc, DatasetClock clock, IList<CctvCamera> cams, IList<Waypoint> places,
                                            IList<PersonAgent> persons, PersonCatalogData cat, MapSpec map)
        {
            var ci = new List<CameraInfo>();
            foreach (var c in cams)
                ci.Add(new CameraInfo { Id = c.id, Name = c.displayName, X = c.X, Y = c.Y, HeightM = c.HeightM, YawDeg = c.YawDeg, PitchDeg = c.PitchDeg, FovDeg = c.FovDeg });
            var pl = new List<PlaceInfo>();
            foreach (var p in places)
                pl.Add(new PlaceInfo { Name = p.displayName, X = p.Position.x, Y = p.Position.z, Aliases = p.aliases });
            var pi = new List<PersonInfo>();
            foreach (var pa in persons)
            {
                if (pa == null) continue;
                var e = cat.Get(pa.pid);
                pi.Add(new PersonInfo
                {
                    Pid = pa.pid, Role = e != null ? e.Role : pa.role,
                    Attributes = e != null ? e.Attributes : JObject.Parse(string.IsNullOrEmpty(pa.attributesJson) ? "{}" : pa.attributesJson),
                });
            }
            return DatasetJson.Manifest(sc, clock, ci, pl, pi, map);
        }
    }

    // 위에서 본 정사영 지도 (북 = +z = 위쪽). 사람 스폰 전에 렌더
    public sealed class MapCapture : System.IDisposable
    {
        readonly GameObject _go;
        readonly Camera _cam;
        readonly RenderTexture _rt;
        public readonly MapSpec Spec;

        public MapCapture(MapSpec spec)
        {
            Spec = spec;
            _rt = RtUtil.Create(spec.WidthPx, spec.HeightPx, "MapRT");
            _go = new GameObject("_MapCamera");
            _go.transform.position = new Vector3((float)spec.CenterX, 300f, (float)spec.CenterY);
            _go.transform.rotation = Quaternion.Euler(90f, 0f, 0f); // 아래를 봄, 화면 위 = +z
            _cam = _go.AddComponent<Camera>();
            _cam.orthographic = true;
            _cam.orthographicSize = (float)spec.OrthoSize;
            _cam.aspect = (float)spec.Aspect;
            _cam.nearClipPlane = 1f;
            _cam.farClipPlane = 600f;
            _cam.clearFlags = CameraClearFlags.SolidColor;
            _cam.backgroundColor = new Color(0.36f, 0.42f, 0.33f);
            _cam.cullingMask = ~(1 << OrientationProbe.Layer);
            _cam.targetTexture = _rt;
            RtUtil.SetupUrp(_cam, true);
        }

        // 렌더가 끝난 뒤 호출 → PNG 저장
        public void Save(string path)
        {
            Texture2D tex = null;
            var buf = new byte[_rt.width * _rt.height * 4];
            RtUtil.ReadPixelsInto(_rt, ref tex, buf);
            File.WriteAllBytes(path, tex.EncodeToPNG());
            Object.Destroy(tex);
        }

        public void Dispose()
        {
            if (_cam != null) _cam.targetTexture = null;
            if (_go != null) Object.Destroy(_go);
            if (_rt != null) { _rt.Release(); Object.Destroy(_rt); }
        }
    }

    public static class LightingPresets
    {
        public static void Apply(string preset, Light sun)
        {
            if (sun == null) return;
            switch ((preset ?? "day").ToLowerInvariant())
            {
                case "evening":
                    sun.transform.rotation = Quaternion.Euler(12f, -60f, 0f);
                    sun.color = new Color(1f, 0.62f, 0.4f);
                    sun.intensity = 0.8f;
                    sun.shadowStrength = 0.8f;
                    RenderSettings.ambientIntensity = 0.55f;
                    break;
                case "overcast":
                    sun.transform.rotation = Quaternion.Euler(65f, -30f, 0f);
                    sun.color = new Color(0.85f, 0.88f, 0.95f);
                    sun.intensity = 0.45f;
                    sun.shadowStrength = 0.25f;
                    RenderSettings.ambientIntensity = 1.2f;
                    break;
                default: // day
                    sun.transform.rotation = Quaternion.Euler(50f, -30f, 0f);
                    sun.color = new Color(1f, 0.96f, 0.88f);
                    sun.intensity = 1.25f;
                    sun.shadowStrength = 0.75f;
                    RenderSettings.ambientIntensity = 1f;
                    break;
            }
            sun.shadows = LightShadows.Soft;
            RenderSettings.sun = sun;
        }
    }
}
