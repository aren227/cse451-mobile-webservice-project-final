// 시나리오 시계: 기록 시작 프레임 기준 프레임 번호/초 (Time.captureFramerate로 1프레임 = 1/fps 초)
using UnityEngine;

namespace CSE451
{
    public static class ScenarioClock
    {
        public static bool Running { get; private set; }
        public static int Fps { get; private set; } = 15;
        static int _startFrame;

        // 프레임 f의 Update/LateUpdate에서 Frame == f
        public static int Frame => Running ? Time.frameCount - _startFrame : -1;
        public static float Seconds => Running ? Mathf.Max(0, Frame) / (float)Fps : 0f;

        // 호출한 다음 프레임이 f = 0
        public static void BeginNextFrame(int fps)
        {
            Fps = Mathf.Max(1, fps);
            _startFrame = Time.frameCount + 1;
            Running = true;
        }

        public static int StartFrame => _startFrame;

        public static void Stop() => Running = false;

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.SubsystemRegistration)]
        static void ResetStatics() { Running = false; _startFrame = 0; Fps = 15; }
    }
}
