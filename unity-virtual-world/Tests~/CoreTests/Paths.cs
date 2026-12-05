// 테스트가 쓰는 경로: 레포 루트는 실행 파일 위치에서 위로 올라가며 asset-gen/persons.json이 있는 폴더를 찾는다
// 바꾸고 싶으면 환경 변수: CSE451_TEST_OUT(임시 출력), FFMPEG_DIR(ffmpeg·ffprobe 폴더), CSE451_PYTHON(overlay_gt.py용 파이썬)
using System;
using System.IO;

static class Paths
{
    public static readonly string Repo = FindRepo();
    public static readonly string Out = Env("CSE451_TEST_OUT") ?? Path.Combine(Path.GetTempPath(), "cse451-coretests");
    static readonly string FfDir = Env("FFMPEG_DIR") ?? "/opt/homebrew/bin";
    public static readonly string Ffmpeg = Path.Combine(FfDir, "ffmpeg");
    public static readonly string Ffprobe = Path.Combine(FfDir, "ffprobe");
    public static readonly string Python = Env("CSE451_PYTHON") ?? Path.Combine(Repo, "Edge_System", "yolov5", ".venv", "bin", "python");
    public static readonly string PersonsJson = Path.Combine(Repo, "asset-gen", "persons.json");
    public static readonly string Scenarios = Path.Combine(Repo, "unity-virtual-world", "Assets", "Scenarios");
    public static readonly string OverlayGt = Path.Combine(Repo, "tools", "overlay_gt.py");

    static string Env(string k) { var v = Environment.GetEnvironmentVariable(k); return string.IsNullOrEmpty(v) ? null : v; }

    static string FindRepo()
    {
        foreach (var start in new[] { AppContext.BaseDirectory, Directory.GetCurrentDirectory() })
            for (var d = new DirectoryInfo(start); d != null; d = d.Parent)
                if (File.Exists(Path.Combine(d.FullName, "asset-gen", "persons.json"))) return d.FullName;
        throw new DirectoryNotFoundException("레포 루트(asset-gen/persons.json)를 찾지 못함");
    }
}
