// 순수 C# — 헷갈리는 인물(hard negative)이 타깃 경로 첫 지점에 "타깃 도착 예정 시각 ± jitter" 안에 닿도록 시각 계산
using System;

namespace CSE451.Core
{
    public static class HardNegativeTiming
    {
        // 코너·가감속·회피 때문에 실제 걸음은 설정 속도보다 조금 느림 → 출발 판단에 쓰는 속도 배율
        public const float SpeedFactor = 0.95f;

        // 도착 목표 시각: [eta − jitter, eta + jitter] 안에서 고르되 0초(기록 시작) 앞으로는 안 감. u = 0~1 난수
        public static float ArriveSec(float eta, float jitterSec, double u)
        {
            float lo = Math.Max(0f, eta - jitterSec), hi = Math.Max(0f, eta + jitterSec);
            return lo + (float)u * (hi - lo);
        }

        // 지금 출발해야 도착 목표 시각에 닿는가 (남은 경로 길이 m, 속도 m/s)
        public static bool ShouldDepart(float now, float remainingM, float speed, float arriveSec) =>
            now + remainingM / Math.Max(0.1f, speed * SpeedFactor) >= arriveSec;
    }
}
