// 순수 C# — 투영된 점들로 bbox/trunc 계산, GT jsonl 한 줄 직렬화 (contracts §1 픽셀, §4.2)
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace CSE451.Core
{
    // 픽셀 좌표 (원점 좌상단, x 오른쪽, y 아래). InFront = 카메라 앞(near 평면 너머)
    public struct ScreenPt
    {
        public double X, Y;
        public bool InFront;
        public ScreenPt(double x, double y, bool inFront) { X = x; Y = y; InFront = inFront; }
    }

    public struct BBoxResult
    {
        public int X1, Y1, X2, Y2;
        public bool Trunc;
        public int Height => Y2 - Y1;
        public int Width => X2 - X1;
    }

    public static class GtMath
    {
        // marginX: 좌우로 더할 여유(px). 화면 밖으로 나간 부분은 잘라내고 trunc=true
        public static bool ComputeBBox(IList<ScreenPt> pts, int width, int height, double marginX, out BBoxResult r)
        {
            r = default;
            double minX = double.MaxValue, minY = double.MaxValue, maxX = double.MinValue, maxY = double.MinValue;
            int front = 0;
            bool anyBehind = false;
            for (int i = 0; i < pts.Count; i++)
            {
                var p = pts[i];
                if (!p.InFront) { anyBehind = true; continue; }
                front++;
                if (p.X < minX) minX = p.X;
                if (p.X > maxX) maxX = p.X;
                if (p.Y < minY) minY = p.Y;
                if (p.Y > maxY) maxY = p.Y;
            }
            if (front == 0) return false;
            minX -= marginX; maxX += marginX;

            r.Trunc = anyBehind || minX < 0 || minY < 0 || maxX > width - 1 || maxY > height - 1;
            double cx1 = Math.Max(0, minX), cy1 = Math.Max(0, minY);
            double cx2 = Math.Min(width - 1, maxX), cy2 = Math.Min(height - 1, maxY);
            if (cx2 <= cx1 || cy2 <= cy1) return false;
            r.X1 = (int)Math.Floor(cx1);
            r.Y1 = (int)Math.Floor(cy1);
            r.X2 = (int)Math.Ceiling(cx2);
            r.Y2 = (int)Math.Ceiling(cy2);
            return r.X2 > r.X1 && r.Y2 > r.Y1;
        }

        public static bool InImage(ScreenPt p, int width, int height) =>
            p.InFront && p.X >= 0 && p.Y >= 0 && p.X < width && p.Y < height;
    }

    public struct GtObj
    {
        public string Pid;
        public BBoxResult Box;
        public double Vis;
    }

    public static class GtJson
    {
        static readonly CultureInfo Inv = CultureInfo.InvariantCulture;

        // {"f":120,"t":"...","objs":[{"pid":"P07","bbox":[412,120,498,356],"vis":0.92,"trunc":false}]}
        public static string Line(int frame, string iso, IList<GtObj> objs, StringBuilder sb = null)
        {
            sb = sb ?? new StringBuilder(256);
            sb.Clear();
            sb.Append("{\"f\":").Append(frame.ToString(Inv));
            sb.Append(",\"t\":\"").Append(iso).Append('"');
            sb.Append(",\"objs\":[");
            for (int i = 0; i < objs.Count; i++)
            {
                var o = objs[i];
                if (i > 0) sb.Append(',');
                sb.Append("{\"pid\":\"").Append(Escape(o.Pid)).Append('"');
                sb.Append(",\"bbox\":[").Append(o.Box.X1.ToString(Inv)).Append(',')
                  .Append(o.Box.Y1.ToString(Inv)).Append(',')
                  .Append(o.Box.X2.ToString(Inv)).Append(',')
                  .Append(o.Box.Y2.ToString(Inv)).Append(']');
                sb.Append(",\"vis\":").Append(FormatVis(o.Vis));
                sb.Append(",\"trunc\":").Append(o.Box.Trunc ? "true" : "false").Append('}');
            }
            sb.Append("]}");
            return sb.ToString();
        }

        public static string FormatVis(double v)
        {
            v = Math.Max(0, Math.Min(1, v));
            return Math.Round(v, 2, MidpointRounding.AwayFromZero).ToString("0.0#", Inv);
        }

        public static string Escape(string s)
        {
            if (string.IsNullOrEmpty(s)) return "";
            var sb = new StringBuilder(s.Length + 4);
            foreach (char c in s)
            {
                switch (c)
                {
                    case '"': sb.Append("\\\""); break;
                    case '\\': sb.Append("\\\\"); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\t': sb.Append("\\t"); break;
                    default:
                        if (c < 0x20) sb.Append("\\u").Append(((int)c).ToString("x4", Inv));
                        else sb.Append(c);
                        break;
                }
            }
            return sb.ToString();
        }
    }
}
