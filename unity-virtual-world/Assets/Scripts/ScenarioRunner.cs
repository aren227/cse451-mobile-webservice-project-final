// 시나리오 실행기: JSON 읽기 → 지도/방향 판정 → 인물 스폰 → 프레임마다 영상+GT 기록 → manifest/tracks 쓰기 → 플레이 종료
// 동기화: 프레임 f의 GT는 LateUpdate(f)에서(렌더 직전 상태), 프레임 f의 영상은 LateUpdate(f+1)에서 RT를 읽음(= f의 렌더 결과)
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using CSE451.Core;
using Unity.AI.Navigation;
using UnityEngine;
using UnityEngine.AI;

namespace CSE451
{
    public enum VFlipMode { Auto, Flip, NoFlip }

    [DefaultExecutionOrder(10000)] // 다른 LateUpdate(애니메이션 등)보다 나중
    public class ScenarioRunner : MonoBehaviour
    {
        [Header("시나리오")]
        public TextAsset scenario;
        [Tooltip("비우지 않으면 TextAsset 대신 이 파일 (프로젝트 폴더 기준 상대 경로 가능)")]
        public string scenarioPathOverride = "";
        [Tooltip("인물 카탈로그 (프로젝트 폴더 기준)")]
        public string personsJsonPath = "../asset-gen/persons.json";
        [Tooltip("출력 루트 (프로젝트 폴더 기준). dataset/<id>/ 에 저장")]
        public string outputRoot = "../dataset";

        [Header("영상")]
        public bool recordVideo = true;
        public string ffmpegPath = "/opt/homebrew/bin/ffmpeg";
        public ReadbackMode readback = ReadbackMode.AsyncGPU;
        public VFlipMode vflip = VFlipMode.Auto;
        [Tooltip("좌상단 OSD (카메라 이름 + 시각). 시나리오의 \"osd\"가 우선")]
        public bool osd = true;
        public string osdFont = "/System/Library/Fonts/AppleSDGothicNeo.ttc";
        public int osdFontSize = 18;
        public string x264Preset = "veryfast";
        public int x264Crf = 20;
        public bool antiAliasing = true;

        [Header("지도 (map.png)")]
        public Vector2 mapCenter = Vector2.zero;
        public Vector2 mapSizeMeters = new Vector2(180, 180);
        public float mapPxPerM = 8f;

        [Header("실행")]
        public Spawner spawner;
        public Light sun;
        public Camera overviewCamera;
        public int warmupFrames = 20;
        public int characterWarmupFrames = 10;
        public bool stopPlayModeWhenDone = true;

        // 에디터 SessionState 키: 마지막 실행이 정상 종료됐는지 (ScenarioMenu의 Run All이 다음 시나리오로 넘어갈지 판단)
        public const string LastRunOkKey = "CSE451.LastRunOk";

        enum Phase { Init, Warmup, CharacterWarmup, Recording, Done, Failed }
        Phase _phase = Phase.Init;
        ScenarioConfig _sc;
        PersonCatalogData _cat;
        DatasetClock _clock;
        string _outDir, _logsDir;
        List<CctvCamera> _cams;
        Dictionary<string, Waypoint> _wps;
        List<PersonAgent> _persons;
        VideoCapture _video;
        GtRecorder _gt;
        MapCapture _map;
        OrientationProbe _probe;
        bool _vflip = true;
        int _phaseFrames;
        int _total;
        float _recStartReal;
        int _lastPct = -1;
        string _status = "";
        StreamWriter _runLog;

        public string Status => _status;

        void Log(string msg)
        {
            Debug.Log("[CSE451] " + msg);
            try { _runLog?.WriteLine($"{DateTime.Now:HH:mm:ss} {msg}"); } catch { }
        }

        void Fail(string msg)
        {
            Debug.LogError("[CSE451] 실패: " + msg);
            try { _runLog?.WriteLine("ERROR " + msg); } catch { }
            _status = "실패: " + msg;
            _phase = Phase.Failed;
            Cleanup(aborted: true);
            StopPlay();
        }

        void Start()
        {
#if UNITY_EDITOR
            UnityEditor.SessionState.SetBool(LastRunOkKey, false); // 정상 종료(FinishRecording)할 때만 true
#endif
            ScenarioClock.Stop();
            try { Init(); }
            catch (Exception e) { Fail(e.Message + "\n" + e.StackTrace); }
        }

        void Init()
        {
            // 1) 설정 읽기
            string json;
            if (!string.IsNullOrEmpty(scenarioPathOverride)) json = File.ReadAllText(ProjectPaths.Resolve(scenarioPathOverride));
            else if (scenario != null) json = scenario.text;
            else throw new InvalidOperationException("ScenarioRunner에 시나리오 JSON이 지정되지 않음");
            _sc = ScenarioConfig.Parse(json);
            string catPath = ProjectPaths.Resolve(personsJsonPath);
            if (!File.Exists(catPath)) throw new FileNotFoundException("persons.json 없음: " + catPath);
            _cat = PersonCatalogData.Parse(File.ReadAllText(catPath));
            _clock = new DatasetClock(_sc.StartTime, _sc.Fps);
            _total = _sc.TotalFrames;

            // 2) 출력 폴더
            _outDir = Path.Combine(ProjectPaths.Resolve(outputRoot), _sc.Id);
            _logsDir = Path.Combine(_outDir, "logs");
            PrepareOutputDir();
            _runLog = new StreamWriter(Path.Combine(_logsDir, "run.log"), false, new UTF8Encoding(false)) { AutoFlush = true };
            Log($"시나리오 {_sc.Id} seed={_sc.Seed} {_sc.DurationSec}s @ {_sc.Fps}fps {_sc.Width}x{_sc.Height} → {_outDir}");
            DatasetWriter.WriteJson(Path.Combine(_outDir, "scenario.json"), _sc.Raw);

            // 3) 실행 환경: 시간 고정, 백그라운드에서도 진행
            Application.runInBackground = true;
            QualitySettings.vSyncCount = 0;
            Application.targetFrameRate = -1;
            Time.captureFramerate = _sc.Fps;
            UnityEngine.Random.InitState(_sc.Seed);
            if (sun == null) sun = FindAnyObjectByType<Light>();
            LightingPresets.Apply(_sc.Lighting, sun);
            if (overviewCamera != null) overviewCamera.depth = -10;

            // 4) 씬 요소
            EnsureNavMesh();
            _cams = FindObjectsByType<CctvCamera>().Where(c => c.gameObject.activeInHierarchy)
                .OrderBy(c => c.id, StringComparer.Ordinal).ToList();
            if (_cams.Count == 0) throw new InvalidOperationException("씬에 CctvCamera가 없음");
            if (_cams.Select(c => c.id).Distinct().Count() != _cams.Count) throw new InvalidOperationException("CctvCamera id 중복");
            _wps = new Dictionary<string, Waypoint>();
            foreach (var w in FindObjectsByType<Waypoint>().OrderBy(w => w.id, StringComparer.Ordinal))
            {
                if (!_wps.ContainsKey(w.id)) _wps[w.id] = w;
                if (!string.IsNullOrEmpty(w.displayName) && !_wps.ContainsKey(w.displayName)) _wps[w.displayName] = w;
            }
            if (spawner == null) spawner = FindAnyObjectByType<Spawner>();
            if (spawner == null) spawner = gameObject.AddComponent<Spawner>();

            _video = new VideoCapture(readback, _sc.Width, _sc.Height, Log);
            _video.SetupCameras(_cams, antiAliasing);

            // 5) 지도 + 방향 판정 카메라 (사람 없이 워밍업 동안 렌더)
            var spec = MapSpec.FromCenter(mapCenter.x, mapCenter.y, mapSizeMeters.x, mapSizeMeters.y, mapPxPerM);
            _map = new MapCapture(spec);
            if (recordVideo && vflip == VFlipMode.Auto) _probe = new OrientationProbe(readback, antiAliasing);
            _phase = Phase.Warmup;
            _phaseFrames = 0;
            _status = "워밍업";
        }

        void PrepareOutputDir()
        {
            Directory.CreateDirectory(_outDir);
            // 이전 실행 결과 중 이 도구가 만드는 파일만 지움
            foreach (var f in Directory.GetFiles(_outDir, "cam*.mp4")) File.Delete(f);
            foreach (var name in new[] { "manifest.json", "tracks.json", "map.png", "scenario.json", "INCOMPLETE.txt" })
            {
                var p = Path.Combine(_outDir, name);
                if (File.Exists(p)) File.Delete(p);
            }
            var gtDir = Path.Combine(_outDir, "gt");
            if (Directory.Exists(gtDir)) foreach (var f in Directory.GetFiles(gtDir, "*.jsonl")) File.Delete(f);
            if (Directory.Exists(_logsDir)) foreach (var f in Directory.GetFiles(_logsDir)) File.Delete(f);
            Directory.CreateDirectory(gtDir);
            Directory.CreateDirectory(_logsDir);
        }

        void EnsureNavMesh()
        {
            var surfaces = FindObjectsByType<NavMeshSurface>();
            foreach (var s in surfaces)
                if (s.navMeshData == null)
                {
                    Log($"NavMeshSurface '{s.name}'가 구워지지 않음 → 런타임에 굽기");
                    s.BuildNavMesh();
                }
            var anyWp = FindAnyObjectByType<Waypoint>();
            if (anyWp != null && !NavMesh.SamplePosition(anyWp.Position, out _, 3f, NavMesh.AllAreas))
                throw new InvalidOperationException("NavMesh가 없음 (CSE451/Rebake NavMesh 실행)");
        }

        static bool ShadersCompiling()
        {
#if UNITY_EDITOR
            return UnityEditor.ShaderUtil.anythingCompiling;
#else
            return false;
#endif
        }

        void LateUpdate()
        {
            try { Step(); }
            catch (Exception e) { Fail(e.Message + "\n" + e.StackTrace); }
        }

        void Step()
        {
            switch (_phase)
            {
                case Phase.Warmup:
                    _phaseFrames++;
                    if ((_phaseFrames < warmupFrames || ShadersCompiling()) && _phaseFrames < 2000) return;
                    // 지금 RT에는 직전 프레임 렌더가 들어 있음
                    _map.Save(Path.Combine(_outDir, "map.png"));
                    Log($"map.png 저장 ({_map.Spec.WidthPx}x{_map.Spec.HeightPx}, origin=({_map.Spec.OriginX},{_map.Spec.OriginY}), {_map.Spec.PxPerM} px/m)");
                    DecideFlip();
                    _map.Dispose();
                    _probe?.Dispose(); _probe = null;
                    // 인물 스폰 (ScenarioClock 시작 전이라 제자리)
                    _persons = spawner.SpawnAll(_sc, _cat, _wps, Log);
                    Log($"인물 {_persons.Count}명 배치");
                    _phase = Phase.CharacterWarmup;
                    _phaseFrames = 0;
                    _status = "캐릭터 워밍업";
                    break;

                case Phase.CharacterWarmup:
                    _phaseFrames++;
                    if ((_phaseFrames < characterWarmupFrames || ShadersCompiling()) && _phaseFrames < 2000) return;
                    BeginRecording();
                    break;

                case Phase.Recording:
                    int s = ScenarioClock.StartFrame, F = Time.frameCount;
                    int fv = F - 1 - s, fg = F - s;
                    if (fv >= 0 && fv < _total && recordVideo) _video.Capture(fv);
                    if (fg >= 0 && fg < _total) _gt.RecordFrame(fg);
                    if (recordVideo && _video.AnyFailed(out var err)) { Fail("영상 기록 실패: " + err + $" (로그: {_logsDir})"); return; }
                    int pct = (int)(100L * Math.Max(0, fg) / _total);
                    if (pct != _lastPct && pct % 5 == 0)
                    {
                        _lastPct = pct;
                        float el = Time.realtimeSinceStartup - _recStartReal;
                        float eta = fg > 0 ? el / fg * (_total - fg) : 0;
                        Log($"{pct}% (frame {fg}/{_total}, {fg / Mathf.Max(0.01f, el):F1} fps, 남은 시간 {eta / 60f:F1}분)");
                    }
                    _status = $"{_sc.Id} 기록 중 frame {Math.Min(fg, _total)}/{_total}";
                    bool done = recordVideo ? fv >= _total - 1 : fg >= _total - 1;
                    if (done) FinishRecording();
                    break;
            }
        }

        void DecideFlip()
        {
            switch (vflip)
            {
                case VFlipMode.Flip: _vflip = true; break;
                case VFlipMode.NoFlip: _vflip = false; break;
                default:
                    if (_probe == null) { _vflip = true; break; }
                    var r = _probe.Evaluate(out var detail);
                    if (r.HasValue) { _vflip = r.Value; Log($"방향 판정: vflip={_vflip} ({detail})"); }
                    else { _vflip = true; Log($"방향 판정 실패 ({detail}) → vflip=true. 영상이 뒤집혀 있으면 ScenarioRunner.vflip을 수동 지정"); }
                    break;
            }
        }

        void BeginRecording()
        {
            if (recordVideo)
            {
                var tmpl = new FfmpegOptions
                {
                    FfmpegPath = ffmpegPath, Fps = _sc.Fps, VFlip = _vflip, Osd = _sc.Osd ?? osd, OsdFont = osdFont,
                    OsdFontSize = osdFontSize, Preset = x264Preset, Crf = x264Crf, QueueCapacity = 6,
                };
                if (!File.Exists(ffmpegPath)) throw new FileNotFoundException($"ffmpeg 없음: {ffmpegPath} (ScenarioRunner.ffmpegPath 설정)");
                _video.StartWriters(tmpl, _outDir, _logsDir, _clock);
            }
            else foreach (var c in _cams) c.Cam.enabled = false; // GT만: 투영 계산만 하고 렌더는 생략
            _gt = new GtRecorder(_cams, _persons, _sc.Width, _sc.Height, _clock, Path.Combine(_outDir, "gt"));
            ScenarioClock.BeginNextFrame(_sc.Fps);
            _recStartReal = Time.realtimeSinceStartup;
            _phase = Phase.Recording;
            Log($"기록 시작: {_total} 프레임 × 카메라 {_cams.Count}대 (vflip={_vflip}, readback={readback})");
        }

        void FinishRecording()
        {
            ScenarioClock.Stop();
            bool videoOk = true;
            if (recordVideo)
            {
                videoOk = _video.Finish(out var rep);
                Log("영상 마무리:\n" + rep);
            }
            _gt.Dispose();
            var tracks = _gt.BuildTracks();
            DatasetWriter.WriteJson(Path.Combine(_outDir, "tracks.json"), tracks);
            var places = _wps.Values.Distinct().Where(w => w.isPlace).OrderBy(w => w.id, StringComparer.Ordinal).ToList();
            var manifest = DatasetWriter.BuildManifest(_sc, _clock, _cams, places, _persons, _cat, _map.Spec);
            DatasetWriter.WriteJson(Path.Combine(_outDir, "manifest.json"), manifest);
            float el = Time.realtimeSinceStartup - _recStartReal;
            LogHardNegativeTiming();
            Log($"완료: GT {_gt.FramesWritten} 프레임, 객체 {_gt.ObjectsWritten}개, {el / 60f:F1}분 소요. 타깃 {_sc.Target} 카메라 순서: {string.Join(" → ", _gt.RouteOf(_sc.Target))}");
            if (!videoOk) File.WriteAllText(Path.Combine(_outDir, "INCOMPLETE.txt"), "영상 인코딩 오류. logs/ 확인\n");
#if UNITY_EDITOR
            UnityEditor.SessionState.SetBool(LastRunOkKey, videoOk); // 여기까지 와야 정상 종료 (Fail·Stop이면 false로 남음)
#endif
            _status = $"{_sc.Id} 완료 → {_outDir}";
            _phase = Phase.Done;
            Cleanup(aborted: false);
            StopPlay();
        }

        // hard negative가 경로 첫 지점에 실제로 닿은 시각 vs 타깃이 같은 지점에 닿은 시각 (±jitter 안인지 확인)
        void LogHardNegativeTiming()
        {
            var target = spawner.Plans.FirstOrDefault(p => p.Mode == "target");
            foreach (var p in spawner.Plans.Where(p => p.Mode == "hard_negative" && p.Behaviour != null))
            {
                var arr = p.Behaviour.RouteArrivedSec;
                string mine = arr.Count > 0 && arr[0] >= 0 ? $"{arr[0]:F0}s" : "도착 안 함";
                var tArr = target?.Behaviour != null ? target.Behaviour.RouteArrivedSec : null;
                string tgt = tArr != null && p.TargetRouteIdx < tArr.Count && tArr[p.TargetRouteIdx] >= 0 ? $"{tArr[p.TargetRouteIdx]:F0}s" : "도착 안 함";
                Log($"hard negative {p.Entry.Pid} @{p.Route[0].id}: 목표 {p.ArriveSec:F0}s, 실제 {mine} / 타깃 예정 {p.TargetEtaSec:F0}s, 실제 {tgt}");
            }
        }

        void Cleanup(bool aborted)
        {
            if (aborted && _phase != Phase.Done)
            {
                try
                {
                    if (_video != null && _video.Recording) _video.Finish(out _);
                    _gt?.Dispose();
                    if (_outDir != null && Directory.Exists(_outDir))
                        File.WriteAllText(Path.Combine(_outDir, "INCOMPLETE.txt"),
                            $"중단됨: {_status}\nGT 프레임 {(_gt != null ? _gt.FramesWritten : 0)}/{_total}\n");
                }
                catch (Exception e) { Debug.LogWarning("[CSE451] 정리 중 오류: " + e.Message); }
            }
            try { _video?.Dispose(); } catch { }
            _video = null;
            try { _map?.Dispose(); } catch { }
            try { _probe?.Dispose(); } catch { }
            _probe = null;
            try { _runLog?.Dispose(); } catch { }
            _runLog = null;
            ScenarioClock.Stop();
            Time.captureFramerate = 0;
        }

        void StopPlay()
        {
            if (!stopPlayModeWhenDone) return;
#if UNITY_EDITOR
            UnityEditor.EditorApplication.isPlaying = false;
#else
            Application.Quit();
#endif
        }

        void OnDisable()
        {
            if (_phase == Phase.Warmup || _phase == Phase.CharacterWarmup || _phase == Phase.Recording)
            {
                _status = "사용자 중단";
                Debug.LogWarning("[CSE451] 기록 도중 플레이 종료 → 지금까지 결과를 닫고 INCOMPLETE.txt 남김");
                _phase = Phase.Failed;
                Cleanup(aborted: true);
            }
        }

        void OnGUI()
        {
            if (string.IsNullOrEmpty(_status)) return;
            GUI.color = Color.white;
            GUI.Box(new Rect(10, 10, 460, 26), _status);
        }
    }
}
