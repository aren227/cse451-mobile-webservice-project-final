// 순수 C# — 원시 RGBA 프레임을 ffmpeg stdin으로 보내 H.264 mp4로 저장 (카메라당 프로세스 1개)
// 프레임 번호 순서를 보장(재정렬 버퍼)하고, 큐가 차면 호출 스레드를 막아 메모리 폭주를 막는다.
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading;

namespace CSE451.Core
{
    public sealed class FfmpegOptions
    {
        public string FfmpegPath = "/opt/homebrew/bin/ffmpeg";
        public string OutputPath;
        public string WorkDir;          // 필터 스크립트·OSD 텍스트·로그 위치 (ffmpeg 작업 폴더)
        public string Tag = "cam";      // 파일 이름 접두어 (cam01 등)
        public int Width = 1280, Height = 720, Fps = 15;
        public bool VFlip;
        public bool Osd;
        public string OsdFont = "/System/Library/Fonts/AppleSDGothicNeo.ttc";
        public string OsdTitle = "";
        public long OsdEpochSeconds;    // 프레임 0의 현지 시각 epoch (gmtime으로 찍음)
        public int OsdFontSize = 18;
        public string Preset = "veryfast";
        public int Crf = 20;
        public int QueueCapacity = 6;
    }

    public sealed class FfmpegWriter : IDisposable
    {
        readonly FfmpegOptions _o;
        readonly int _frameBytes;
        readonly ConcurrentBag<byte[]> _pool = new ConcurrentBag<byte[]>();
        readonly Dictionary<int, byte[]> _pending = new Dictionary<int, byte[]>();
        readonly Action<string> _log;
        BlockingCollection<byte[]> _queue;
        Process _proc;
        Thread _thread;
        StreamWriter _stderrLog;
        readonly object _logLock = new object();
        int _next;
        volatile bool _failed;
        int _written;
        bool _finished;

        public string Error { get; private set; }
        public bool Failed => _failed;
        public int FramesWritten => Volatile.Read(ref _written);
        public int FramesSubmitted => _next;
        public int FrameBytes => _frameBytes;
        public string CommandLine { get; private set; }

        public FfmpegWriter(FfmpegOptions o, Action<string> log = null)
        {
            _o = o;
            _frameBytes = o.Width * o.Height * 4;
            _log = log ?? (s => { });
        }

        static int _cachedMajor = int.MinValue;
        static string _cachedPath;

        // "ffmpeg version 8.1.1 ..." → 8 (실패 시 -1)
        public static int ProbeMajorVersion(string ffmpegPath)
        {
            if (_cachedPath == ffmpegPath && _cachedMajor != int.MinValue) return _cachedMajor;
            int major = -1;
            try
            {
                var psi = new ProcessStartInfo(ffmpegPath, "-hide_banner -version")
                {
                    UseShellExecute = false, RedirectStandardOutput = true, RedirectStandardError = true, CreateNoWindow = true
                };
                using (var p = Process.Start(psi))
                {
                    string line = p.StandardOutput.ReadLine() ?? "";
                    p.StandardOutput.ReadToEnd();
                    p.WaitForExit(5000);
                    var parts = line.Split(' ');
                    for (int i = 0; i + 1 < parts.Length; i++)
                        if (parts[i] == "version")
                        {
                            string v = parts[i + 1].TrimStart('n');
                            int dot = v.IndexOf('.');
                            int.TryParse(dot > 0 ? v.Substring(0, dot) : v, out major);
                            break;
                        }
                }
            }
            catch { major = -1; }
            _cachedPath = ffmpegPath; _cachedMajor = major;
            return major;
        }

        static bool HasFilterSpecial(string s) => s.IndexOfAny(new[] { ':', '\\', '\'', ',', ';', '[', ']', '"' }) >= 0;

        // 필터 스크립트 내용 (없으면 null). OSD 시각 형식은 ffmpeg 8.1에서 확인한 이스케이프 그대로.
        public string BuildFilterScript(out string osdTextFile)
        {
            osdTextFile = null;
            var parts = new List<string>();
            if (_o.VFlip) parts.Add("vflip");
            bool osd = _o.Osd;
            if (osd && (string.IsNullOrEmpty(_o.OsdFont) || !File.Exists(_o.OsdFont) || HasFilterSpecial(_o.OsdFont)))
            {
                _log($"[ffmpeg] OSD 끔: 폰트 없음/경로 특수문자 ({_o.OsdFont})");
                osd = false;
            }
            if (osd)
            {
                osdTextFile = _o.Tag + "_osd.txt";
                int fs = _o.OsdFontSize;
                int pad = Math.Max(6, fs / 2);
                string common = $"fontfile={_o.OsdFont}:fontsize={fs}:fontcolor=white:borderw=2:bordercolor=black@0.8";
                parts.Add($"drawtext={common}:textfile={osdTextFile}:x={pad}:y={pad}");
                parts.Add($"drawtext={common}:text='%{{pts\\:gmtime\\:{_o.OsdEpochSeconds}\\:%Y-%m-%d %H\\\\\\:%M\\\\\\:%S}}':x={pad}:y={pad + fs + 6}");
            }
            return parts.Count == 0 ? null : string.Join(",", parts);
        }

        public List<string> BuildArgs(string filterScriptName, int ffmpegMajor)
        {
            var a = new List<string>
            {
                "-y", "-hide_banner", "-loglevel", "warning", "-nostats",
                "-f", "rawvideo", "-pix_fmt", "rgba", "-s", $"{_o.Width}x{_o.Height}", "-framerate", _o.Fps.ToString(),
                "-i", "pipe:0",
            };
            if (filterScriptName != null)
            {
                if (ffmpegMajor >= 7) { a.Add("-/vf"); a.Add(filterScriptName); }
                else { a.Add("-filter_script:v"); a.Add(filterScriptName); }
            }
            // contracts §4.2: -g {2*fps} -bf 0 (2초 키프레임, B-프레임 없음 → RTSP 중간 접속 안정)
            a.AddRange(new[] { "-an", "-c:v", "libx264", "-preset", _o.Preset, "-crf", _o.Crf.ToString(),
                "-pix_fmt", "yuv420p", "-g", (_o.Fps * 2).ToString(), "-bf", "0" });
            // 입력 프레임 1개 = 출력 프레임 1개 (복제/누락 없음)
            if (ffmpegMajor >= 5 || ffmpegMajor < 0) { a.Add("-fps_mode"); a.Add("passthrough"); }
            else { a.Add("-vsync"); a.Add("passthrough"); }
            a.AddRange(new[] { "-movflags", "+faststart", _o.OutputPath });
            return a;
        }

        // Mono(셸 규칙)/.NET(윈도 규칙) 모두에서 같게 해석되도록 따옴표·백슬래시는 허용하지 않음
        public static string JoinArgs(IList<string> args)
        {
            var sb = new StringBuilder();
            foreach (var x in args)
            {
                if (x.IndexOf('"') >= 0 || x.IndexOf('\\') >= 0)
                    throw new ArgumentException("ffmpeg 인자에 따옴표/백슬래시를 쓸 수 없음: " + x);
                if (sb.Length > 0) sb.Append(' ');
                if (x.Length == 0 || x.IndexOfAny(new[] { ' ', '\t', '\'' }) >= 0) sb.Append('"').Append(x).Append('"');
                else sb.Append(x);
            }
            return sb.ToString();
        }

        public void Start()
        {
            if (string.IsNullOrEmpty(_o.FfmpegPath) || !File.Exists(_o.FfmpegPath))
                throw new FileNotFoundException("ffmpeg를 찾을 수 없음: " + _o.FfmpegPath);
            Directory.CreateDirectory(_o.WorkDir);
            Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(_o.OutputPath)));

            int major = ProbeMajorVersion(_o.FfmpegPath);
            string script = BuildFilterScript(out string osdFile);
            string scriptName = null;
            if (osdFile != null)
                File.WriteAllText(Path.Combine(_o.WorkDir, osdFile), _o.OsdTitle ?? "", new UTF8Encoding(false));
            if (script != null)
            {
                scriptName = _o.Tag + "_vf.txt";
                File.WriteAllText(Path.Combine(_o.WorkDir, scriptName), script, new UTF8Encoding(false));
            }
            var args = BuildArgs(scriptName, major);
            CommandLine = _o.FfmpegPath + " " + JoinArgs(args);

            _stderrLog = new StreamWriter(Path.Combine(_o.WorkDir, _o.Tag + "_ffmpeg.log"), false, new UTF8Encoding(false)) { AutoFlush = true };
            _stderrLog.WriteLine(CommandLine);

            var psi = new ProcessStartInfo(_o.FfmpegPath, JoinArgs(args))
            {
                UseShellExecute = false,
                RedirectStandardInput = true,
                RedirectStandardError = true,
                RedirectStandardOutput = true,
                CreateNoWindow = true,
                WorkingDirectory = _o.WorkDir,
            };
            _proc = new Process { StartInfo = psi, EnableRaisingEvents = true };
            _proc.ErrorDataReceived += (s, e) => { if (e.Data != null) lock (_logLock) { try { _stderrLog?.WriteLine(e.Data); } catch { } } };
            _proc.OutputDataReceived += (s, e) => { };
            if (!_proc.Start()) throw new IOException("ffmpeg 시작 실패");
            _proc.BeginErrorReadLine();
            _proc.BeginOutputReadLine();

            _queue = new BlockingCollection<byte[]>(Math.Max(1, _o.QueueCapacity));
            _thread = new Thread(Loop) { IsBackground = true, Name = "ffmpeg-" + _o.Tag };
            _thread.Start();
        }

        void Loop()
        {
            Stream stdin = null;
            try { stdin = _proc.StandardInput.BaseStream; }
            catch (Exception e) { Fail("stdin 열기 실패: " + e.Message); }
            foreach (var buf in _queue.GetConsumingEnumerable())
            {
                if (!_failed && stdin != null)
                {
                    try { stdin.Write(buf, 0, _frameBytes); Interlocked.Increment(ref _written); }
                    catch (Exception e) { Fail("파이프 쓰기 실패(ffmpeg 종료?): " + e.Message); }
                }
                _pool.Add(buf);
            }
            try { stdin?.Flush(); stdin?.Close(); } catch { }
        }

        void Fail(string msg)
        {
            if (_failed) return;
            Error = msg;
            _failed = true;
        }

        public byte[] Rent()
        {
            if (_pool.TryTake(out var b)) return b;
            return new byte[_frameBytes];
        }

        // 프레임 소유권을 넘긴다. 번호 순서대로 ffmpeg에 들어간다.
        public void Submit(int frameIndex, byte[] rgba)
        {
            if (rgba == null || rgba.Length < _frameBytes) throw new ArgumentException("버퍼 크기 부족");
            if (_finished) { _pool.Add(rgba); return; }
            if (frameIndex < _next || _pending.ContainsKey(frameIndex))
            {
                _log($"[ffmpeg {_o.Tag}] 중복 프레임 {frameIndex} 무시");
                _pool.Add(rgba);
                return;
            }
            if (frameIndex != _next) { _pending[frameIndex] = rgba; return; }
            _queue.Add(rgba);
            _next++;
            while (_pending.TryGetValue(_next, out var b))
            {
                _pending.Remove(_next);
                _queue.Add(b);
                _next++;
            }
        }

        public void SubmitBlack(int frameIndex)
        {
            var b = Rent();
            Array.Clear(b, 0, b.Length);
            Submit(frameIndex, b);
        }

        // stdin 닫고 종료 대기. 성공 여부 반환
        public bool Finish(int timeoutMs = 120000)
        {
            if (_finished) return !_failed;
            _finished = true;
            if (_pending.Count > 0)
            {
                Fail($"빠진 프레임 있음: 다음 기대 {_next}, 대기 {_pending.Count}개");
                _pending.Clear();
            }
            try { _queue?.CompleteAdding(); } catch { }
            _thread?.Join(timeoutMs);
            bool ok = !_failed;
            if (_proc != null)
            {
                if (!_proc.WaitForExit(timeoutMs))
                {
                    try { _proc.Kill(); } catch { }
                    Fail("ffmpeg 종료 시간 초과");
                    ok = false;
                }
                else
                {
                    _proc.WaitForExit(); // 비동기 stderr 읽기 마무리
                    if (_proc.ExitCode != 0) { Fail("ffmpeg 종료 코드 " + _proc.ExitCode); ok = false; }
                }
            }
            lock (_logLock)
            {
                try { _stderrLog?.WriteLine($"# frames written={FramesWritten} ok={ok} {Error}"); _stderrLog?.Dispose(); } catch { }
                _stderrLog = null;
            }
            return ok;
        }

        public void Dispose()
        {
            if (!_finished)
            {
                try { Finish(10000); } catch { }
            }
            try { _proc?.Dispose(); } catch { }
            _proc = null;
        }
    }
}
