// 카메라별 RenderTexture → GPU 읽기(AsyncGPUReadback 또는 ReadPixels) → ffmpeg stdin → camXX.mp4
// 프레임 f의 렌더 결과는 프레임 f+1의 LateUpdate에서 요청한다 (그 시점 RT = 직전 프레임 렌더). ScenarioRunner 참고.
using System;
using System.Collections.Generic;
using System.IO;
using CSE451.Core;
using UnityEngine;
using UnityEngine.Experimental.Rendering;
using UnityEngine.Rendering;
using UnityEngine.Rendering.Universal;

namespace CSE451
{
    public enum ReadbackMode { AsyncGPU, ReadPixels }

    public static class RtUtil
    {
        public static GraphicsFormat ColorFormat =>
            QualitySettings.activeColorSpace == ColorSpace.Linear ? GraphicsFormat.R8G8B8A8_SRGB : GraphicsFormat.R8G8B8A8_UNorm;

        public static RenderTexture Create(int w, int h, string name)
        {
            var desc = new RenderTextureDescriptor(w, h, ColorFormat, 24) { msaaSamples = 1, useMipMap = false, autoGenerateMips = false };
            var rt = new RenderTexture(desc) { name = name };
            rt.Create();
            return rt;
        }

        // URP 카메라 공통 설정 (CCTV와 방향 판정 카메라가 같은 경로로 렌더되도록)
        public static void SetupUrp(Camera cam, bool smaa)
        {
            var d = cam.GetUniversalAdditionalCameraData();
            if (d == null) return;
            // 후처리는 항상 켬(톤매핑·색 보정 Volume). 안티에일리어싱만 옵션. 픽셀을 옮기는 효과는 Volume에 없음 → GT 그대로
            d.renderPostProcessing = true;
            d.antialiasing = smaa ? AntialiasingMode.SubpixelMorphologicalAntiAliasing : AntialiasingMode.None;
            d.antialiasingQuality = AntialiasingQuality.Medium;
            d.renderShadows = true;
            d.requiresDepthTexture = false;
            d.requiresColorTexture = false;
        }

        // 동기 읽기 (ReadPixels): 결과는 Unity 텍스처 규약(행 0 = 아래)
        public static void ReadPixelsInto(RenderTexture rt, ref Texture2D tex, byte[] dst)
        {
            if (tex == null || tex.width != rt.width || tex.height != rt.height)
                tex = new Texture2D(rt.width, rt.height, TextureFormat.RGBA32, false, QualitySettings.activeColorSpace != ColorSpace.Linear);
            var prev = RenderTexture.active;
            RenderTexture.active = rt;
            tex.ReadPixels(new Rect(0, 0, rt.width, rt.height), 0, 0, false);
            RenderTexture.active = prev;
            var data = tex.GetRawTextureData<byte>();
            data.CopyTo(dst);
        }
    }

    // 읽어 온 버퍼의 첫 행이 화면 위쪽인지 확인: 위 절반만 빨간 화면을 렌더해서 읽어 봄
    public sealed class OrientationProbe : IDisposable
    {
        public const int Layer = 31;
        readonly GameObject _camGo, _quad;
        readonly RenderTexture _rt;
        readonly Camera _cam;
        Texture2D _tex;
        readonly ReadbackMode _mode;

        public OrientationProbe(ReadbackMode mode, bool smaa)
        {
            _mode = mode;
            _rt = RtUtil.Create(64, 64, "OrientationProbeRT");
            _camGo = new GameObject("_OrientationProbeCam");
            _camGo.transform.position = new Vector3(0, -500, 0);
            _cam = _camGo.AddComponent<Camera>();
            _cam.orthographic = true;
            _cam.orthographicSize = 1f;
            _cam.nearClipPlane = 0.1f;
            _cam.farClipPlane = 10f;
            _cam.clearFlags = CameraClearFlags.SolidColor;
            _cam.backgroundColor = Color.black;
            _cam.cullingMask = 1 << Layer;
            _cam.targetTexture = _rt;
            RtUtil.SetupUrp(_cam, smaa);
            _quad = GameObject.CreatePrimitive(PrimitiveType.Quad);
            _quad.name = "_OrientationProbeQuad";
            UnityEngine.Object.Destroy(_quad.GetComponent<Collider>());
            _quad.layer = Layer;
            _quad.transform.position = new Vector3(0, -500 + 0.5f, 2f);
            _quad.transform.localScale = new Vector3(4f, 1f, 1f); // 화면 위 절반
            var sh = Shader.Find("Universal Render Pipeline/Unlit");
            if (sh == null) sh = Shader.Find("Unlit/Color");
            var m = new Material(sh);
            if (m.HasProperty("_BaseColor")) m.SetColor("_BaseColor", Color.red);
            if (m.HasProperty("_Color")) m.SetColor("_Color", Color.red);
            _quad.GetComponent<Renderer>().sharedMaterial = m;
        }

        // 렌더가 한 번 이상 끝난 뒤 호출. true = 버퍼가 아래→위 순서라 vflip 필요. null = 판정 실패
        public bool? Evaluate(out string detail)
        {
            var buf = new byte[_rt.width * _rt.height * 4];
            try
            {
                if (_mode == ReadbackMode.AsyncGPU)
                {
                    var req = AsyncGPUReadback.Request(_rt, 0);
                    req.WaitForCompletion();
                    if (req.hasError) { detail = "readback error"; return null; }
                    req.GetData<byte>().CopyTo(buf);
                }
                else RtUtil.ReadPixelsInto(_rt, ref _tex, buf);
            }
            catch (Exception e) { detail = e.Message; return null; }
            int w = _rt.width, h = _rt.height;
            byte first = buf[(2 * w + w / 2) * 4], last = buf[((h - 3) * w + w / 2) * 4];
            detail = $"row0.R={first} rowN.R={last}";
            if (first > 128 && last < 64) return false;
            if (last > 128 && first < 64) return true;
            return null;
        }

        public void Dispose()
        {
            if (_cam != null) _cam.targetTexture = null;
            if (_camGo != null) UnityEngine.Object.Destroy(_camGo);
            if (_quad != null) UnityEngine.Object.Destroy(_quad);
            if (_rt != null) { _rt.Release(); UnityEngine.Object.Destroy(_rt); }
            if (_tex != null) UnityEngine.Object.Destroy(_tex);
        }
    }

    public sealed class VideoCapture : IDisposable
    {
        sealed class Stream
        {
            public CctvCamera Cam;
            public RenderTexture Rt;
            public FfmpegWriter Writer;
            public readonly Queue<KeyValuePair<int, AsyncGPUReadbackRequest>> Pending = new Queue<KeyValuePair<int, AsyncGPUReadbackRequest>>();
            public Texture2D Tex;
        }

        readonly List<Stream> _streams = new List<Stream>();
        readonly ReadbackMode _mode;
        readonly int _w, _h;
        readonly Action<string> _log;
        public int MaxInFlight = 3;
        public int ReadbackErrors { get; private set; }
        public bool Recording { get; private set; }

        public VideoCapture(ReadbackMode mode, int w, int h, Action<string> log)
        {
            _mode = mode; _w = w; _h = h; _log = log;
        }

        // 모든 CCTV 카메라를 RT로 렌더하게 설정 (기록 안 해도 GT 투영을 위해 해상도는 맞춤)
        public void SetupCameras(IList<CctvCamera> cams, bool smaa)
        {
            foreach (var c in cams)
            {
                var rt = RtUtil.Create(_w, _h, c.id + "_RT");
                var cam = c.Cam;
                cam.targetTexture = rt;
                cam.aspect = _w / (float)_h;
                cam.cullingMask &= ~(1 << OrientationProbe.Layer);
                RtUtil.SetupUrp(cam, smaa);
                cam.enabled = true;
                _streams.Add(new Stream { Cam = c, Rt = rt });
            }
        }

        public void StartWriters(FfmpegOptions template, string outDir, string logsDir, DatasetClock clock)
        {
            foreach (var s in _streams)
            {
                var o = new FfmpegOptions
                {
                    FfmpegPath = template.FfmpegPath, Width = _w, Height = _h, Fps = template.Fps,
                    VFlip = template.VFlip, Osd = template.Osd, OsdFont = template.OsdFont, OsdFontSize = template.OsdFontSize,
                    OsdTitle = $"{s.Cam.id.ToUpperInvariant()} {s.Cam.displayName}", OsdEpochSeconds = clock.OsdEpochSeconds,
                    Preset = template.Preset, Crf = template.Crf, QueueCapacity = template.QueueCapacity,
                    OutputPath = Path.Combine(outDir, s.Cam.id + ".mp4"), WorkDir = logsDir, Tag = s.Cam.id,
                };
                s.Writer = new FfmpegWriter(o, _log);
                s.Writer.Start();
                _log?.Invoke($"[video] {s.Cam.id}: {s.Writer.CommandLine}");
            }
            Recording = true;
        }

        public bool AnyFailed(out string msg)
        {
            foreach (var s in _streams)
                if (s.Writer != null && s.Writer.Failed) { msg = $"{s.Cam.id}: {s.Writer.Error}"; return true; }
            msg = null;
            return false;
        }

        // 지금 RT에 들어 있는 렌더 결과를 프레임 frameIndex로 보냄
        public void Capture(int frameIndex)
        {
            if (!Recording) return;
            foreach (var s in _streams)
            {
                if (_mode == ReadbackMode.AsyncGPU)
                {
                    s.Pending.Enqueue(new KeyValuePair<int, AsyncGPUReadbackRequest>(frameIndex, AsyncGPUReadback.Request(s.Rt, 0)));
                }
                else
                {
                    var buf = s.Writer.Rent();
                    RtUtil.ReadPixelsInto(s.Rt, ref s.Tex, buf);
                    s.Writer.Submit(frameIndex, buf);
                }
            }
            Pump(false);
        }

        // 끝난 요청을 순서대로 ffmpeg에 넘김. 대기 요청이 많으면 가장 오래된 것을 기다림
        public void Pump(bool waitAll)
        {
            foreach (var s in _streams)
            {
                while (s.Pending.Count > 0)
                {
                    var kv = s.Pending.Peek();
                    var req = kv.Value;
                    if (!req.done)
                    {
                        if (waitAll || s.Pending.Count > MaxInFlight) req.WaitForCompletion();
                        else break;
                    }
                    s.Pending.Dequeue();
                    if (req.hasError)
                    {
                        ReadbackErrors++;
                        _log?.Invoke($"[video] {s.Cam.id} frame {kv.Key}: GPU readback 오류 → 검은 프레임");
                        s.Writer.SubmitBlack(kv.Key);
                        continue;
                    }
                    var buf = s.Writer.Rent();
                    var data = req.GetData<byte>();
                    if (data.Length >= buf.Length) NativeCopy(data, buf);
                    else { Array.Clear(buf, 0, buf.Length); ReadbackErrors++; }
                    s.Writer.Submit(kv.Key, buf);
                }
            }
        }

        static void NativeCopy(Unity.Collections.NativeArray<byte> src, byte[] dst)
        {
            if (src.Length == dst.Length) src.CopyTo(dst);
            else Unity.Collections.NativeArray<byte>.Copy(src, dst, dst.Length);
        }

        // 남은 요청 처리 후 ffmpeg 종료. 카메라별 결과 문자열
        public bool Finish(out string report)
        {
            Pump(true);
            bool ok = true;
            var sb = new System.Text.StringBuilder();
            foreach (var s in _streams)
            {
                if (s.Writer == null) continue;
                bool r = s.Writer.Finish();
                ok &= r;
                sb.AppendLine($"  {s.Cam.id}: frames={s.Writer.FramesWritten} ok={r} {s.Writer.Error}");
            }
            Recording = false;
            report = sb.ToString();
            return ok;
        }

        public void Dispose()
        {
            foreach (var s in _streams)
            {
                try { s.Writer?.Dispose(); } catch { }
                if (s.Cam != null && s.Cam.Cam != null) s.Cam.Cam.targetTexture = null;
                if (s.Rt != null) { s.Rt.Release(); UnityEngine.Object.Destroy(s.Rt); }
                if (s.Tex != null) UnityEngine.Object.Destroy(s.Tex);
            }
            _streams.Clear();
            Recording = false;
        }
    }
}
