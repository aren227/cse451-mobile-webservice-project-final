// 프레임별 GT: 본 투영 bbox + 레이캐스트 가시율 → gt/camXX.jsonl (빈 프레임도 한 줄), 1Hz 궤적, 카메라 등장 구간
// contracts §4.2: vis = (화면 안 && 안 가려진 점) / 전체 점, bbox는 화면 안으로 clip, 잘렸으면 trunc
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using CSE451.Core;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace CSE451
{
    public sealed class GtRecorder : IDisposable
    {
        readonly List<CctvCamera> _cams;
        readonly List<PersonAgent> _persons;
        readonly int _w, _h, _fps;
        readonly DatasetClock _clock;
        readonly StreamWriter[] _writers;
        readonly AppearanceMerger[,] _merge;
        readonly List<TrajPoint>[] _traj;
        readonly RaycastHit[] _hits = new RaycastHit[16];
        readonly List<Vector3> _body = new List<Vector3>(24), _extent = new List<Vector3>(32);
        readonly List<ScreenPt> _scr = new List<ScreenPt>(32);
        readonly List<GtObj> _objs = new List<GtObj>(32);
        readonly StringBuilder _sb = new StringBuilder(1024);
        public float MaxDistance = 80f;
        public int LayerMask = Physics.DefaultRaycastLayers & ~(1 << OrientationProbe.Layer);
        public int FramesWritten { get; private set; }
        public int ObjectsWritten { get; private set; }

        public GtRecorder(List<CctvCamera> cams, List<PersonAgent> persons, int w, int h, DatasetClock clock, string gtDir)
        {
            _cams = cams; _persons = persons; _w = w; _h = h; _clock = clock; _fps = clock.Fps;
            Directory.CreateDirectory(gtDir);
            _writers = new StreamWriter[cams.Count];
            for (int i = 0; i < cams.Count; i++)
                _writers[i] = new StreamWriter(Path.Combine(gtDir, cams[i].id + ".jsonl"), false, new UTF8Encoding(false), 1 << 16) { NewLine = "\n" };
            _merge = new AppearanceMerger[cams.Count, persons.Count];
            for (int c = 0; c < cams.Count; c++)
                for (int p = 0; p < persons.Count; p++) _merge[c, p] = new AppearanceMerger();
            _traj = new List<TrajPoint>[persons.Count];
            for (int p = 0; p < persons.Count; p++) _traj[p] = new List<TrajPoint>();
        }

        public void RecordFrame(int f)
        {
            Physics.SyncTransforms(); // 이번 프레임에 움직인 콜라이더 반영
            string iso = _clock.FrameIso(f);
            for (int c = 0; c < _cams.Count; c++)
            {
                _objs.Clear();
                var cc = _cams[c];
                var cam = cc.Cam;
                Vector3 camPos = cam.transform.position, fwd = cam.transform.forward;
                float fpx = 0.5f * _h / Mathf.Tan(cam.fieldOfView * 0.5f * Mathf.Deg2Rad);
                for (int p = 0; p < _persons.Count; p++)
                {
                    var pa = _persons[p];
                    if (pa == null || !pa.gameObject.activeInHierarchy) continue;
                    Vector3 center = pa.Center;
                    float depth = Vector3.Dot(center - camPos, fwd);
                    if (depth < -1.5f || (center - camPos).sqrMagnitude > MaxDistance * MaxDistance) continue;
                    if (Measure(cam, camPos, fpx, depth, pa, out var box, out double vis))
                    {
                        _objs.Add(new GtObj { Pid = pa.pid, Box = box, Vis = vis });
                        if (AppearanceMerger.Qualifies(Math.Round(vis, 2), box.Height)) _merge[c, p].Add(f);
                    }
                }
                _objs.Sort((a, b) => string.CompareOrdinal(a.Pid, b.Pid));
                _writers[c].WriteLine(GtJson.Line(f, iso, _objs, _sb));
                ObjectsWritten += _objs.Count;
            }
            if (f % _fps == 0)
            {
                for (int p = 0; p < _persons.Count; p++)
                {
                    var pos = _persons[p] != null ? _persons[p].transform.position : Vector3.zero;
                    _traj[p].Add(new TrajPoint(f / (double)_fps, pos.x, pos.z));
                }
            }
            FramesWritten++;
        }

        bool Measure(Camera cam, Vector3 camPos, float fpx, float depth, PersonAgent pa, out BBoxResult box, out double vis)
        {
            box = default; vis = 0;
            pa.GetGtPoints(_body, _extent);
            if (_body.Count == 0) return false;
            _scr.Clear();
            for (int i = 0; i < _extent.Count; i++) _scr.Add(Project(cam, _extent[i]));
            float margin = depth > 0.3f ? pa.GtMarginM * fpx / depth : 0f;
            if (!GtMath.ComputeBBox(_scr, _w, _h, margin, out box)) return false;
            if (box.Height < AppearanceMerger.MinHeightPx) return false; // 기록 대상 아님 → 레이캐스트 생략

            int visible = 0;
            for (int i = 0; i < _body.Count; i++)
            {
                var sp = i < _scr.Count ? _scr[i] : Project(cam, _body[i]);
                if (!GtMath.InImage(sp, _w, _h)) continue; // 화면 밖 = 안 보임
                if (!Occluded(camPos, _body[i], pa)) visible++;
            }
            vis = visible / (double)_body.Count;
            return vis > 0 && Math.Round(vis, 2) > 0;
        }

        // 픽셀 좌표 (좌상단 원점)
        ScreenPt Project(Camera cam, Vector3 world)
        {
            var s = cam.WorldToScreenPoint(world);
            return new ScreenPt(s.x, _h - s.y, s.z > cam.nearClipPlane);
        }

        bool Occluded(Vector3 from, Vector3 to, PersonAgent self)
        {
            Vector3 d = to - from;
            float dist = d.magnitude;
            if (dist < 0.05f) return false;
            int n = Physics.RaycastNonAlloc(from, d / dist, _hits, dist - 0.03f, LayerMask, QueryTriggerInteraction.Ignore);
            for (int i = 0; i < n; i++)
                if (!self.IsOwnCollider(_hits[i].collider)) return true;
            return false;
        }

        // tracks.json (contracts §4.3) — 병합 규칙은 AppearanceMerger.Merge (먼저 1초 미만 끊김 병합 → 0.5초 미만 버림)
        public JObject BuildTracks()
        {
            var camIds = new List<string>();
            foreach (var c in _cams) camIds.Add(c.id);
            var pids = new List<string>();
            foreach (var pa in _persons) pids.Add(pa != null ? pa.pid : "?");
            var traj = new List<IList<TrajPoint>>();
            foreach (var t in _traj) traj.Add(t);
            return DatasetJson.Tracks(_clock, camIds, pids, (c, p) => _merge[c, p].RawRuns, traj);
        }

        public List<string> RouteOf(string pid) => DatasetJson.CameraSequence(BuildTracks(), pid);

        public void Dispose()
        {
            if (_writers == null) return;
            foreach (var w in _writers) { try { w?.Flush(); w?.Dispose(); } catch { } }
        }
    }
}
