// 순수 C# — 3×3 블록 도시 배치 데이터 (에디터 빌더와 오프라인 테스트가 같이 씀)
// 좌표: x = Unity x, z = Unity z (contracts의 y), 단위 m. 북 = +z
using System;
using System.Collections.Generic;

namespace CSE451.Core
{
    public static class CityLayout
    {
        public const float RoadHalf = 4f;          // 도로 폭 8m
        public const float SidewalkW = 3f;         // 인도 폭 3m
        public const float CurbH = 0.15f;          // 인도·공원 높이 (보행면)
        public static readonly float[] Lines = { -75f, -25f, 25f, 75f };   // 도로 중심선 (x, z 공통)
        public static readonly float[] Blocks = { -50f, 0f, 50f };         // 블록 중심
        public const float BlockHalf = 21f;        // 블록 중심 → 도로 가장자리
        public const float InteriorHalf = 18f;     // 블록 중심 → 인도 안쪽 가장자리
        public const float OuterRoadEdge = 79f;    // 외곽 도로 바깥 가장자리
        public const float OuterWalkEdge = 82f;    // 외곽 인도 바깥 가장자리
        public const float ParkCX = 0f, ParkCZ = -50f;
        public const float WalkOffset = RoadHalf + SidewalkW * 0.5f; // 교차로 중심 → 인도 모서리 중심 (5.5m)

        public static bool IsPark(float bx, float bz) => Math.Abs(bx - ParkCX) < 0.01f && Math.Abs(bz - ParkCZ) < 0.01f;

        public struct WaypointDef
        {
            public string Id, NameKo;
            public float X, Z;
            public bool IsPlace;
            public string[] Aliases;
        }

        public struct CameraDef
        {
            public string Id, NameKo;
            public float X, Z, Height, LookX, LookZ, Pitch, Fov;
            public float Yaw => (float)Angles.YawFromDir(LookX - X, LookZ - Z);
        }

        public struct BuildingDef
        {
            public string SlotId, Category;
            public float CX, CZ, SX, SZ, Height, FacingYaw;
        }

        static WaypointDef P(string id, string ko, float x, float z, params string[] aliases) =>
            new WaypointDef { Id = id, NameKo = ko, X = x, Z = z, IsPlace = true, Aliases = aliases };

        // 장소(매니페스트 places로 나감) — 모두 인도/공원 위
        public static readonly WaypointDef[] Places =
        {
            P("park_center",    "중앙공원",          0f,    -50f,  "공원", "중앙 공원"),
            P("park_gate",      "중앙공원 입구",      0f,    -30.5f, "공원 입구", "공원 정문", "중앙공원 정문"),
            P("park_west_gate", "중앙공원 서문",     -19.5f, -50f,  "공원 서문", "공원 서쪽 입구"),
            P("bus_stop_1",     "중앙로 버스정류장",  30.5f,  8f,    "버스정류장", "버스 정류장", "정류장"),
            P("store_1",        "편의점 앞",          52f,    19.5f, "편의점", "편의점앞"),
            P("apt_gate",       "아파트 정문",        69.5f,  52f,   "아파트", "아파트 단지", "아파트 입구"),
            P("market",         "시장 입구",         -30.5f,  0f,    "시장", "전통시장", "시장 앞"),
            P("school_gate",    "초등학교 정문",     -50f,    30.5f, "초등학교", "학교", "학교 앞"),
            P("station",        "지하철역 출구",      0f,     30.5f, "지하철역", "지하철", "역 앞"),
            P("cafe",           "카페거리",           19.5f,  0f,    "카페", "카페 거리"),
            P("clinic",         "보건소 앞",         -50f,   -30.5f, "보건소"),
            P("center_office",  "주민센터",           0f,     19.5f, "동사무소", "행정복지센터"),
        };

        // 교차로 id: wp_<행 A~D(북→남)><열 1~4(서→동)>, 위치는 도시 중심 쪽 인도 모서리
        public static string IntersectionId(int row, int col) => $"wp_{(char)('A' + row)}{col + 1}";

        public static IEnumerable<WaypointDef> Intersections()
        {
            for (int r = 0; r < 4; r++)
                for (int c = 0; c < 4; c++)
                {
                    float cx = Lines[c], cz = Lines[3 - r];
                    float x = cx + (cx > 0 ? -WalkOffset : WalkOffset);
                    float z = cz + (cz > 0 ? -WalkOffset : WalkOffset);
                    yield return new WaypointDef
                    {
                        Id = IntersectionId(r, c), NameKo = $"교차로 {(char)('A' + r)}{c + 1}",
                        X = x, Z = z, IsPlace = false, Aliases = new string[0],
                    };
                }
        }

        public static List<WaypointDef> AllWaypoints()
        {
            var l = new List<WaypointDef>(Places);
            l.AddRange(Intersections());
            return l;
        }

        public static WaypointDef? FindWaypoint(string id)
        {
            foreach (var w in AllWaypoints()) if (w.Id == id || w.NameKo == id) return w;
            return null;
        }

        static CameraDef C(string id, string ko, float x, float z, float h, float lx, float lz, float pitch, float fov) =>
            new CameraDef { Id = id, NameKo = ko, X = x, Z = z, Height = h, LookX = lx, LookZ = lz, Pitch = pitch, Fov = fov };

        // CCTV 8대: 교차로·공원 입구 위주, 서로 사이에 사각지대
        public static readonly CameraDef[] Cameras =
        {
            C("cam01", "중앙공원 입구",       5f,    -19.6f, 3.5f,  0f,    -33f,  28f, 62f),
            C("cam02", "공원 동쪽 사거리",    30.6f, -19.6f, 3.6f,  21f,   -29f,  27f, 63f),
            C("cam03", "중앙로 버스정류장",   31.6f, -4f,    3.4f,  30.5f,  10f,  26f, 62f),
            C("cam04", "편의점 앞",           67f,    20.4f, 3.5f,  52f,    18.5f, 27f, 62f),
            C("cam05", "아파트 정문",         70.4f,  64f,   3.5f,  69.5f,  50f,  28f, 62f),
            C("cam06", "공원 서쪽 사거리",   -30.6f, -19.6f, 3.6f, -21f,   -29f,  27f, 63f),
            C("cam07", "시장 입구",          -31.6f, -12f,   3.5f, -30.5f,  2f,   27f, 62f),
            C("cam08", "초등학교 정문",      -37f,    31.6f, 3.5f, -51f,    29.5f, 27f, 62f),
        };

        // 블록별 건물 슬롯 용도 (순서: 북서, 북동, 남서, 남동). 공원 블록은 제외
        static string[] CategoriesFor(float bx, float bz)
        {
            if (bx < 0 && bz > 0) return new[] { "residential", "shop", "school", "school" };
            if (bx == 0 && bz > 0) return new[] { "office", "office", "station", "shop" };
            if (bx > 0 && bz > 0) return new[] { "apartment", "apartment", "apartment", "apartment" };
            if (bx < 0 && bz == 0) return new[] { "residential", "market", "shop", "market" };
            if (bx == 0 && bz == 0) return new[] { "community_center", "cafe", "office", "cafe" };
            if (bx > 0 && bz == 0) return new[] { "shop", "convenience", "office", "residential" };
            if (bx < 0 && bz < 0) return new[] { "clinic", "shop", "residential", "residential" };
            return new[] { "office", "shop", "residential", "residential" };
        }

        static float BaseHeight(string cat)
        {
            switch (cat)
            {
                case "apartment": return 30f;
                case "office": return 22f;
                case "school": return 13f;
                case "market": return 6f;
                case "convenience": return 4.5f;
                case "cafe": return 8f;
                case "shop": return 9f;
                case "clinic": return 11f;
                case "station": return 7f;
                case "community_center": return 12f;
                default: return 14f;
            }
        }

        public static List<BuildingDef> Buildings()
        {
            var list = new List<BuildingDef>();
            for (int i = 0; i < 3; i++)
                for (int j = 0; j < 3; j++)
                {
                    float bx = Blocks[i], bz = Blocks[j];
                    if (IsPark(bx, bz)) continue;
                    var cats = CategoriesFor(bx, bz);
                    // 셀: 내부 36m를 2×2로 (골목 4m), 건물은 셀 안에서 1m 여유
                    float[] cxs = { bx - 9.5f, bx + 9.5f };
                    float[] czs = { bz + 9.5f, bz - 9.5f };
                    int k = 0;
                    for (int zi = 0; zi < 2; zi++)
                        for (int xi = 0; xi < 2; xi++, k++)
                        {
                            string cat = cats[k];
                            string id = $"B{i}{j}_{k}";
                            double h01 = (StableHash.Fnv1a(id) % 1000) / 1000.0;
                            float h = BaseHeight(cat) * (float)(0.85 + 0.3 * h01);
                            float sx = 15f, sz = 15f;
                            if (cat == "convenience" || cat == "cafe") { sz = 11f; }
                            float cz = czs[zi];
                            // 작은 가게는 도로 쪽으로 붙임
                            if (sz < 15f) cz += (zi == 0 ? 1 : -1) * (15f - sz) * 0.5f;
                            list.Add(new BuildingDef
                            {
                                SlotId = id, Category = cat, CX = cxs[xi], CZ = cz, SX = sx, SZ = sz, Height = h,
                                FacingYaw = zi == 0 ? 0f : 180f,
                            });
                        }
                }
            return list;
        }

        // 주차 차량 (도로 가장자리). 트럭 2대는 cam02/cam06에서 공원 입구로의 긴 대각 시선을 가려
        // 입구가 먼 카메라 가장자리에 잠깐 잡히는 것을 막는다 (오프라인 커버리지 테스트로 확인)
        public static List<BuildingDef> Vehicles()
        {
            BuildingDef V(string id, string cat, float x, float z, float sx, float sz, float h) =>
                new BuildingDef { SlotId = id, Category = cat, CX = x, CZ = z, SX = sx, SZ = sz, Height = h, FacingYaw = sx > sz ? 90f : 0f };
            return new List<BuildingDef>
            {
                V("V0", "truck",  8f,   -27.4f, 7.5f, 2.4f, 3.0f),
                V("V1", "truck", -8f,   -27.4f, 7.5f, 2.4f, 3.0f),
                V("V2", "car",   -50f,   22.6f, 4.4f, 1.8f, 1.5f),
                V("V3", "car",    55f,  -22.6f, 4.4f, 1.8f, 1.5f),
                V("V4", "car",   -45f,  -27.4f, 4.4f, 1.8f, 1.5f),
                V("V5", "car",    22.6f, 48f,   1.8f, 4.4f, 1.5f),
                V("V6", "car",   -72.6f,-40f,   1.8f, 4.4f, 1.5f),
            };
        }

        // 시나리오 예시 경로 (실제 NavMesh 경로에 가까운 꺾은선, 오프라인 커버리지 테스트용)
        public static readonly float[][] RouteS1Path =
        {
            new[] { 0f, -50f }, new[] { 0f, -30.5f }, new[] { 19.5f, -30.5f }, new[] { 19.5f, -19.5f },
            new[] { 30.5f, -19.5f }, new[] { 30.5f, 8f }, new[] { 30.5f, 19.5f }, new[] { 52f, 19.5f },
            new[] { 69.5f, 19.5f }, new[] { 69.5f, 30.5f }, new[] { 69.5f, 52f }, new[] { 69.5f, 69.5f },
        };

        public static readonly float[][] RouteS2Path =
        {
            new[] { 0f, -50f }, new[] { 0f, -30.5f }, new[] { -19.5f, -30.5f }, new[] { -19.5f, -19.5f },
            new[] { -30.5f, -19.5f }, new[] { -30.5f, 0f }, new[] { -30.5f, 19.5f }, new[] { -30.5f, 30.5f },
            new[] { -50f, 30.5f }, new[] { -69.5f, 30.5f }, new[] { -69.5f, 19.5f },
        };
    }

    // 속성 색 이름 → RGB (자리표시 마네킹 색칠용, attributes.json의 13색)
    public static class AttributeColors
    {
        public static void Get(string name, out float r, out float g, out float b)
        {
            switch (name)
            {
                case "black": r = 0.06f; g = 0.06f; b = 0.07f; break;
                case "white": r = 0.92f; g = 0.92f; b = 0.90f; break;
                case "gray": r = 0.50f; g = 0.50f; b = 0.52f; break;
                case "red": r = 0.80f; g = 0.08f; b = 0.08f; break;
                case "orange": r = 0.95f; g = 0.48f; b = 0.08f; break;
                case "yellow": r = 0.95f; g = 0.85f; b = 0.12f; break;
                case "green": r = 0.13f; g = 0.52f; b = 0.20f; break;
                case "blue": r = 0.16f; g = 0.36f; b = 0.80f; break;
                case "navy": r = 0.07f; g = 0.10f; b = 0.32f; break;
                case "purple": r = 0.45f; g = 0.18f; b = 0.60f; break;
                case "pink": r = 0.96f; g = 0.56f; b = 0.72f; break;
                case "brown": r = 0.42f; g = 0.26f; b = 0.13f; break;
                case "beige": r = 0.86f; g = 0.78f; b = 0.60f; break;
                default: r = 0.5f; g = 0.5f; b = 0.5f; break;
            }
        }

        // 청바지 파랑은 데님 톤으로
        public static void GetBottom(string type, string name, out float r, out float g, out float b)
        {
            if (type == "jeans" && name == "blue") { r = 0.22f; g = 0.34f; b = 0.58f; return; }
            Get(name, out r, out g, out b);
        }
    }
}
