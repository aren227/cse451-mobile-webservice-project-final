// 순수 C# (UnityEngine 의존 없음) — 프레임 번호 ↔ ISO 8601 시각 변환 (contracts §1, §4.2)
using System;
using System.Globalization;
using System.Text.RegularExpressions;

namespace CSE451.Core
{
    public sealed class DatasetClock
    {
        public readonly DateTimeOffset Start;
        public readonly int Fps;
        public readonly string StartRaw;

        static readonly Regex OffsetRe = new Regex(@"(Z|[+-]\d{2}:\d{2})$");

        public DatasetClock(string startIso, int fps)
        {
            if (fps <= 0) throw new ArgumentException("fps must be > 0");
            if (string.IsNullOrEmpty(startIso)) throw new ArgumentException("start_time is empty");
            // 오프셋이 없으면 KST(+09:00)로 간주
            string s = startIso.Trim();
            if (!OffsetRe.IsMatch(s)) s += "+09:00";
            StartRaw = s;
            Start = DateTimeOffset.Parse(s, CultureInfo.InvariantCulture, DateTimeStyles.None);
            Fps = fps;
        }

        // 정수 연산으로 ms 계산 (소수점 이하 버림 = Python isoformat(timespec='milliseconds')와 동일)
        public static long FrameToMillis(long frame, int fps) => frame * 1000L / fps;

        public DateTimeOffset FrameToTime(long frame) =>
            Start.AddTicks(FrameToMillis(frame, Fps) * TimeSpan.TicksPerMillisecond);

        // 예: 2026-12-05T14:00:08.000+09:00
        public string FrameIso(long frame) => Format(FrameToTime(frame));

        public static string Format(DateTimeOffset t) =>
            t.ToString("yyyy-MM-dd'T'HH:mm:ss.fffzzz", CultureInfo.InvariantCulture);

        // OSD용: 화면에 현지(시나리오 오프셋) 시각을 찍기 위한 epoch 값
        public long OsdEpochSeconds => Start.ToUnixTimeSeconds() + (long)Start.Offset.TotalSeconds;
    }
}
