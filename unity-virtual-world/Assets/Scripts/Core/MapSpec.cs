// 순수 C# — map.png 좌표 변환 (contracts §4.1)
// px = (x - origin_x) * px_per_m,  py = (origin_y - y) * px_per_m   (origin = 지도 좌상단 월드 좌표, 위쪽 = +y = 북)
using System;

namespace CSE451.Core
{
    public struct MapSpec
    {
        public double OriginX, OriginY, PxPerM;
        public int WidthPx, HeightPx;

        public static MapSpec FromCenter(double centerX, double centerY, double sizeXm, double sizeYm, double pxPerM)
        {
            int w = (int)Math.Round(sizeXm * pxPerM);
            int h = (int)Math.Round(sizeYm * pxPerM);
            return new MapSpec
            {
                PxPerM = pxPerM, WidthPx = w, HeightPx = h,
                OriginX = centerX - w / (2.0 * pxPerM),
                OriginY = centerY + h / (2.0 * pxPerM),
            };
        }

        public double CenterX => OriginX + WidthPx / (2.0 * PxPerM);
        public double CenterY => OriginY - HeightPx / (2.0 * PxPerM);
        // 정사영 카메라 orthographicSize (세로 반높이, m)
        public double OrthoSize => HeightPx / (2.0 * PxPerM);
        public double Aspect => (double)WidthPx / HeightPx;

        public void WorldToPixel(double x, double y, out double px, out double py)
        {
            px = (x - OriginX) * PxPerM;
            py = (OriginY - y) * PxPerM;
        }

        public void PixelToWorld(double px, double py, out double x, out double y)
        {
            x = OriginX + px / PxPerM;
            y = OriginY - py / PxPerM;
        }
    }

    public static class Angles
    {
        // [0, 360)
        public static double NormYaw(double deg)
        {
            double d = deg % 360.0;
            if (d < 0) d += 360.0;
            if (d >= 360.0 - 1e-9) d = 0;
            return d;
        }

        // Unity eulerAngles.x (0~360) → 아래로 숙인 각 (-180~180, 양수 = 아래)
        public static double NormPitch(double eulerX)
        {
            double d = eulerX % 360.0;
            if (d > 180.0) d -= 360.0;
            if (d < -180.0) d += 360.0;
            return d;
        }

        // 수평 방향 (dx, dz) → yaw (0 = +z(북), 90 = +x(동))
        public static double YawFromDir(double dx, double dz) => NormYaw(Math.Atan2(dx, dz) * 180.0 / Math.PI);

        public static double HorizontalFov(double vfovDeg, double aspect) =>
            2.0 * Math.Atan(Math.Tan(vfovDeg * Math.PI / 360.0) * aspect) * 180.0 / Math.PI;
    }
}
