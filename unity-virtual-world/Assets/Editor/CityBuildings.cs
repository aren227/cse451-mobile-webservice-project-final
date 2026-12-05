// 건물 외관: 창문 파사드(칸 3m·층 3m 기준 UV), 1층 상가 정면 + 한글 간판, 옥상 난간·계단실, 아파트 동 번호
// + 도시 바깥(외곽 인도 밖 85m~) 배경 건물 줄. 콜라이더는 기존 Body 박스 그대로(GT 가림 동일), 장식은 렌더러만
using System;
using System.Collections.Generic;
using System.Linq;
using CSE451.Core;
using UnityEditor;
using UnityEngine;

namespace CSE451.EditorTools
{
    public static class CityBuildings
    {
        const float Bay = 3f, Floor = 3f, GroundH = 4f, ShopTop = 3f, SignY0 = 3.05f, SignY1 = 3.95f;

        sealed class Kit
        {
            public string Name, Facade, Wall;
            public float WallTile = 3f, OffU, OffV;
            public int Nb = 4, Nf = 2;
            public Color Flat;
            public Color[] Tints;
        }

        static readonly Kit Brick = new Kit { Name = "Brick", Facade = "FacadeBrick", Wall = "Bricks080B", WallTile = 1.5f, Flat = new Color(0.70f, 0.42f, 0.32f),
            Tints = new[] { Color.white, new Color(0.88f, 0.80f, 0.76f), new Color(1f, 0.95f, 0.90f) } };
        static readonly Kit Painted = new Kit { Name = "Painted", Facade = "FacadePainted", Wall = "PaintedPlaster006", Flat = new Color(0.78f, 0.74f, 0.68f),
            Tints = new[] { Color.white, new Color(0.93f, 0.96f, 1f), new Color(1f, 0.94f, 0.84f) } };
        static readonly Kit Tiles = new Kit { Name = "Tiles", Facade = "FacadeTiles", Wall = "Tiles009", Flat = new Color(0.85f, 0.85f, 0.83f),
            Tints = new[] { Color.white, new Color(0.90f, 0.90f, 0.92f), new Color(0.97f, 0.93f, 0.86f) } };
        static readonly Kit Apt = new Kit { Name = "Apt", Facade = "FacadeApt", Wall = "Plaster005", Flat = new Color(0.88f, 0.87f, 0.84f),
            Tints = new[] { Color.white, new Color(1f, 0.96f, 0.90f), new Color(0.94f, 0.96f, 1f) } };
        static readonly Kit School = new Kit { Name = "School", Facade = "FacadeSchool", Wall = "Plaster005", Flat = new Color(0.86f, 0.78f, 0.62f),
            Tints = new[] { new Color(1f, 0.92f, 0.78f) } };
        // Facade018A: 6×6 창, 창 중심이 칸 경계 → 반 칸 이동
        static readonly Kit F18 = new Kit { Name = "F18", Facade = "Facade018A", Wall = "Concrete030", Nb = 6, Nf = 6, OffU = -0.5f, OffV = -0.5f,
            Flat = new Color(0.62f, 0.48f, 0.42f), Tints = new[] { Color.white, new Color(0.93f, 0.88f, 0.86f) } };

        sealed class Spec
        {
            public string Id, Category;
            public float SX, SZ, H;
            public Kit Kit;
            public int Tint;
            public bool HasShops, AptSides;
            public readonly bool[] ShopFace = new bool[4];
            public Material Roof;
            public int AptNo = -1;
            public uint Hash;
        }

        // 면 순서: 0 정면(+z), 1 뒤(-z), 2 +x, 3 -x (슬롯 로컬)
        static readonly Vector3[] Faces = { Vector3.forward, Vector3.back, Vector3.right, Vector3.left };

        // 간판 아틀라스 칸 번호 (make_city_textures.py SIGNS 순서)
        const int SignEdge = 27;
        static readonly int[] ShopPool = { 1, 3, 4, 5, 6, 8, 9, 10, 11, 12, 20, 21, 22, 23, 24, 25, 26 };
        static readonly Dictionary<string, int[]> CatPool = new Dictionary<string, int[]>
        {
            { "market", new[] { 10, 24, 25, 12, 5 } }, { "office", new[] { 1, 2, 3, 21, 22 } }, { "cafe", new[] { 21, 2 } },
            { "convenience", new[] { 26, 12 } }, { "clinic", new[] { 1 } }, { "station", new[] { 2, 26, 20 } },
            { "community_center", new[] { 3, 1 } },
        };
        static readonly Dictionary<string, int> MainSign = new Dictionary<string, int>
        {
            { "market", 18 }, { "convenience", 0 }, { "cafe", 2 }, { "clinic", 14 }, { "station", 17 },
            { "community_center", 15 }, { "school", 16 }, { "office", 7 },
        };
        // 간판 → 상가 정면 종류 (0 편의점,1 카페,2 약국,3 식당,4 미용실,5 부동산,6 은행·관공서,7 빈 가게)
        static readonly Dictionary<int, int> StoreOf = new Dictionary<int, int>
        {
            { 0, 0 }, { 26, 0 }, { 12, 0 }, { 20, 0 }, { 8, 0 }, { 2, 1 }, { 21, 1 }, { 11, 1 }, { 1, 2 }, { 9, 2 }, { 13, 2 },
            { 5, 3 }, { 6, 3 }, { 22, 3 }, { 24, 3 }, { 25, 3 }, { 10, 3 }, { 18, 3 }, { 23, 3 }, { 4, 4 }, { 3, 5 },
            { 7, 6 }, { 14, 6 }, { 15, 6 }, { 17, 6 },
        };

        static Material FacadeMat(Kit k, int t) =>
            CityMaterials.Tex($"Fac_{k.Name}_{t}", k.Facade, Vector2.one, k.Tints[t], k.Flat * k.Tints[t], 1f);

        static Material WallMat(Kit k, int t) =>
            CityMaterials.TexM($"Wall_{k.Name}_{t}", k.Wall, k.WallTile, k.Tints[t], k.Flat * k.Tints[t], 1f);

        static Material RoofGreen => CityMaterials.TexM("Roof_Green", "Concrete030", 3f, new Color(0.55f, 0.74f, 0.58f), new Color(0.40f, 0.60f, 0.45f));
        static Material RoofConcrete => CityMaterials.TexM("Roof_Concrete", "Concrete030", 3f, new Color(0.92f, 0.92f, 0.92f), new Color(0.6f, 0.6f, 0.6f));
        static Material RoofTiles => CityMaterials.TexM("Roof_Tiles", "RoofingTiles012B", 2f, Color.white, new Color(0.55f, 0.30f, 0.22f));
        static Material StoreMat => CityMaterials.Tex("Storefront", "Storefront", Vector2.one, Color.white, new Color(0.25f, 0.30f, 0.35f), 1f);
        static Material SignMat => CityMaterials.Tex("Signs", "Signs", Vector2.one, Color.white, new Color(0.80f, 0.30f, 0.20f), 0.55f);

        static float H01(uint h, int k) => ((h >> (k * 5)) % 1000) / 1000f;

        static Spec StyleFor(string id, string cat, float sx, float sz, float h)
        {
            uint hs = (uint)StableHash.Fnv1a(id);
            var s = new Spec { Id = id, Category = cat, SX = sx, SZ = sz, H = h, Hash = hs, HasShops = true, Roof = RoofGreen };
            Kit[] pick;
            switch (cat)
            {
                case "apartment": pick = new[] { Apt }; s.HasShops = false; s.AptSides = true; break;
                case "office": pick = new[] { Tiles, F18 }; s.Roof = RoofConcrete; break;
                case "residential": pick = new[] { Brick, F18, Painted }; break;
                case "shop": pick = new[] { Painted, Brick, Tiles }; break;
                case "school": pick = new[] { School }; s.HasShops = false; s.Roof = RoofConcrete; break;
                case "market": pick = new[] { Painted }; s.Roof = RoofTiles; break;
                case "convenience": pick = new[] { Tiles }; s.Roof = RoofConcrete; break;
                case "cafe": pick = new[] { Brick }; s.Roof = RoofTiles; break;
                case "clinic": case "station": pick = new[] { Tiles }; s.Roof = RoofConcrete; break;
                case "community_center": pick = new[] { Brick, Tiles }; s.Roof = RoofConcrete; break;
                default: pick = new[] { Brick, Painted }; break;
            }
            s.Kit = pick[hs % pick.Length];
            s.Tint = (int)((hs / 7) % (uint)s.Kit.Tints.Length);
            return s;
        }

        // ---------------------------------------------------------------- 도시 안 건물 슬롯
        public static void Build(Transform env)
        {
            var root = new GameObject("Buildings").transform;
            root.SetParent(env, false);
            int apt = 0;
            foreach (var b in CityLayout.Buildings())
            {
                var slotGo = new GameObject($"Slot_{b.SlotId}_{b.Category}");
                slotGo.transform.SetParent(root, false);
                slotGo.transform.position = new Vector3(b.CX, CityLayout.CurbH, b.CZ);
                slotGo.transform.rotation = Quaternion.Euler(0, b.FacingYaw, 0);
                var slot = slotGo.AddComponent<BuildingSlot>();
                slot.slotId = b.SlotId; slot.category = b.Category; slot.footprint = new Vector2(b.SX, b.SZ); slot.height = b.Height;
                var ph = new GameObject("Placeholder");
                ph.transform.SetParent(slotGo.transform, false);

                var s = StyleFor(b.SlotId, b.Category, b.SX, b.SZ, b.Height);
                if (s.AptSides) s.AptNo = apt++;
                if (s.HasShops)
                {
                    s.ShopFace[0] = true;
                    // 바깥쪽 옆면(동서 도로 쪽)에도 상가
                    float bx = CityLayout.Blocks.OrderBy(c => Mathf.Abs(c - b.CX)).First();
                    float side = Mathf.Sign(b.CX - bx) * (Mathf.Abs(b.FacingYaw) < 1f ? 1f : -1f);
                    s.ShopFace[side > 0 ? 2 : 3] = true;
                }

                // Body: 기존과 같은 큐브(콜라이더 포함)에 메시만 교체
                var body = GameObject.CreatePrimitive(PrimitiveType.Cube);
                body.name = "Body";
                body.transform.SetParent(ph.transform, false);
                body.transform.localPosition = new Vector3(0, b.Height / 2, 0);
                body.transform.localScale = new Vector3(b.SX, b.Height, b.SZ);
                var mb = new MeshBuilder();
                AddBody(mb, s, p => new Vector3(p.x / s.SX, p.y / s.H - 0.5f, p.z / s.SZ));
                body.GetComponent<MeshFilter>().sharedMesh = mb.ToMesh("Bld_" + b.SlotId, out var mats);
                body.GetComponent<MeshRenderer>().sharedMaterials = mats;
                GameObjectUtility.SetStaticEditorFlags(body, StaticEditorFlags.BatchingStatic);

                var det = new MeshBuilder();
                AddDetails(det, s);
                det.Attach("Details", ph.transform);
                slot.current = ph;
            }
        }

        // ---------------------------------------------------------------- 외벽·지붕
        static void FaceFrame(Spec s, int f, out Vector3 n, out Vector3 r, out Vector3 origin, out float L)
        {
            n = Faces[f];
            r = Vector3.Cross(Vector3.up, -n);
            L = Mathf.Abs(r.x) * s.SX + Mathf.Abs(r.z) * s.SZ;
            float D = Mathf.Abs(n.x) * s.SX * 0.5f + Mathf.Abs(n.z) * s.SZ * 0.5f;
            origin = n * D - r * (L * 0.5f);
        }

        // 창 층이 시작하는 높이 (상가 면은 1층 위, 같은 건물의 다른 면도 층 맞춤)
        static float FacadeStart(Spec s, int f) => s.ShopFace[f] ? GroundH : (s.HasShops ? GroundH % Floor : 0f);

        static float FacadeTop(Spec s, float a)
        {
            int n = Mathf.FloorToInt((s.H - a - 0.6f) / Floor);
            return n >= 1 ? a + n * Floor : a;
        }

        static void AddBody(MeshBuilder mb, Spec s, Func<Vector3, Vector3> map)
        {
            var fac = FacadeMat(s.Kit, s.Tint);
            var wall = WallMat(s.Kit, s.Tint);
            float yAlign = s.HasShops ? GroundH : 0f;
            float uo = H01(s.Hash, 1) * 7f;
            for (int f = 0; f < 4; f++)
            {
                FaceFrame(s, f, out var n, out var r, out var o, out float L);
                bool plainOnly = s.AptSides && f >= 2;
                float a = plainOnly ? s.H : FacadeStart(s, f);
                float top = plainOnly ? s.H : FacadeTop(s, a);
                int bays = Mathf.Max(1, Mathf.RoundToInt(L / Bay));
                float bw = L / bays;
                void Zone(float y0, float y1, bool facade)
                {
                    if (y1 - y0 < 0.01f) return;
                    Vector2 uv0, uv1;
                    if (facade)
                    {
                        uv0 = new Vector2((0 + s.Kit.OffU) / s.Kit.Nb, ((y0 - yAlign) / Floor + s.Kit.OffV) / s.Kit.Nf);
                        uv1 = new Vector2((L / bw + s.Kit.OffU) / s.Kit.Nb, ((y1 - yAlign) / Floor + s.Kit.OffV) / s.Kit.Nf);
                    }
                    else
                    {
                        uv0 = new Vector2(uo, y0);
                        uv1 = new Vector2(uo + L, y1);
                    }
                    Vector3 p0 = o + Vector3.up * y0;
                    mb.Quad(map(p0), map(p0 + Vector3.up * (y1 - y0)), map(p0 + Vector3.up * (y1 - y0) + r * L), map(p0 + r * L), n,
                        uv0, new Vector2(uv0.x, uv1.y), uv1, new Vector2(uv1.x, uv0.y), facade ? fac : wall);
                }
                if (top > a)
                {
                    Zone(0, a, false);
                    Zone(a, top, true);
                    Zone(top, s.H, false);
                }
                else Zone(0, s.H, false);
            }
            // 지붕
            float hx = s.SX / 2, hz = s.SZ / 2;
            mb.Quad(map(new Vector3(-hx, s.H, -hz)), map(new Vector3(-hx, s.H, hz)), map(new Vector3(hx, s.H, hz)), map(new Vector3(hx, s.H, -hz)), Vector3.up,
                new Vector2(-hx, -hz), new Vector2(-hx, hz), new Vector2(hx, hz), new Vector2(hx, -hz), s.Roof);
        }

        // ---------------------------------------------------------------- 상가·간판·난간·동 번호
        static (Vector2, Vector2) SignCell(int i)
        {
            int col = i % 2, row = i / 2;
            const float e = 1.5f / 2048f;
            float v1 = 1f - row * 146f / 2048f - e, v0 = 1f - (row + 1) * 146f / 2048f + e;
            return (new Vector2(col * 0.5f + e, v0), new Vector2(col * 0.5f + 0.5f - e, v1));
        }

        static (Vector2, Vector2) StoreCell(int i)
        {
            int col = i % 2, row = i / 2;
            return (new Vector2(col * 0.5f, 1f - (row + 1) * 0.25f), new Vector2(col * 0.5f + 0.5f, 1f - row * 0.25f));
        }

        static (Vector2, Vector2) MeterRect(Vector3 n, Vector3 size)
        {
            CityMeshes.FaceBasis(n, out var r, out var t);
            return (Vector2.zero, new Vector2(Mathf.Abs(Vector3.Dot(r, size)), Mathf.Abs(Vector3.Dot(t, size))));
        }

        static void SignBox(MeshBuilder det, Vector3 center, Vector3 size, Vector3 front, int cell)
        {
            var main = SignCell(cell);
            var edgeC = SignCell(SignEdge);
            var mid = (edgeC.Item1 + edgeC.Item2) * 0.5f;
            det.Box(center, size, SignMat, n => Vector3.Dot(n, front) > 0.9f ? main : (mid, mid), bottom: true);
        }

        static void AddDetails(MeshBuilder det, Spec s)
        {
            var wall = WallMat(s.Kit, s.Tint);
            for (int f = 0; f < 4; f++)
            {
                if (!s.ShopFace[f]) continue;
                FaceFrame(s, f, out var n, out var r, out var o, out float L);
                int shops = Mathf.Max(1, Mathf.RoundToInt(L / 7f));
                float sw = L / shops;
                for (int i = 0; i < shops; i++)
                {
                    uint h = (uint)StableHash.Fnv1a($"{s.Id}/{f}/{i}");
                    int sign;
                    if (f == 0 && i == 0 && MainSign.TryGetValue(s.Category, out var ms)) sign = ms;
                    else if (CatPool.TryGetValue(s.Category, out var pool)) sign = pool[h % pool.Length];
                    else sign = ShopPool[h % ShopPool.Length];
                    bool vacant = sign < 0 || (!MainSign.ContainsKey(s.Category) && h % 100 < 10);
                    int store = vacant ? 7 : (StoreOf.TryGetValue(sign, out var st) ? st : new[] { 0, 3, 5 }[h % 3]);
                    float s0 = i * sw + 0.3f, s1 = (i + 1) * sw - 0.3f;
                    var (u0, u1) = StoreCell(store);
                    det.Face(o + r * s0 + n * 0.04f, r * (s1 - s0), Vector3.up * ShopTop, n, u0, u1, StoreMat);
                    if (vacant) continue;
                    float w = Mathf.Min(s1 - s0 - 0.1f, (SignY1 - SignY0) * 7f);
                    float mid = (s0 + s1) * 0.5f;
                    var c = o + r * mid + n * 0.13f + Vector3.up * ((SignY0 + SignY1) * 0.5f);
                    var size = Abs(r * w) + Abs(n * 0.22f) + Vector3.up * (SignY1 - SignY0);
                    SignBox(det, c, size, n, sign);
                }
            }
            // 학교 이름: 옥상 아래 띠에 큰 간판
            if (s.Category == "school" && MainSign.TryGetValue("school", out var schoolSign))
            {
                FaceFrame(s, 0, out var n, out var r, out var o, out float L);
                float top = FacadeTop(s, FacadeStart(s, 0));
                float band = s.H - top, sh = Mathf.Min(1.2f, band - 0.12f);
                if (sh > 0.4f)
                {
                    float w = Mathf.Min(L - 1f, sh * 7f);
                    var c = o + r * (L / 2) + n * 0.1f + Vector3.up * (top + band / 2);
                    SignBox(det, c, Abs(r * w) + Abs(n * 0.15f) + Vector3.up * sh, n, schoolSign);
                }
            }
            // 아파트 옆면 동 번호
            if (s.AptNo >= 0)
            {
                var decal = CityMaterials.Cutout("AptNumbers", "AptNumbers", Color.black);
                if (decal != null)
                    for (int f = 2; f < 4; f++)
                    {
                        FaceFrame(s, f, out var n, out var r, out var o, out float L);
                        int cell = s.AptNo % 4, col = cell % 2, row = cell / 2;
                        var u0 = new Vector2(col * 0.5f, 1f - (row + 1) * 0.5f);
                        var u1 = new Vector2(col * 0.5f + 0.5f, 1f - row * 0.5f);
                        det.Face(o + r * (L / 2 - 3.2f) + n * 0.03f + Vector3.up * (s.H - 6.2f), r * 6.4f, Vector3.up * 3.2f, n, u0, u1, decal);
                    }
            }
            // 2층 간판 (학원·치과 등): 상가 건물 정면, 1·2층 창 사이 벽. F18은 창이 커서 생략
            if (s.HasShops && s.Kit != F18 && s.H >= 9f && s.Category != "convenience" && H01(s.Hash, 4) < 0.6f)
            {
                FaceFrame(s, 0, out var n, out var r, out var o, out float L);
                int[] upper = { 19, 13, 23, 3, 1 };
                int sign = upper[(s.Hash / 13) % (uint)upper.Length];
                float w = Mathf.Min(L - 1f, 6.3f), mid = L * (H01(s.Hash, 5) < 0.5f ? 0.3f : 0.7f);
                mid = Mathf.Clamp(mid, w / 2 + 0.3f, L - w / 2 - 0.3f);
                var c = o + r * mid + n * 0.12f + Vector3.up * (GroundH + 3.2f);
                SignBox(det, c, Abs(r * w) + Abs(n * 0.2f) + Vector3.up * 0.9f, n, sign);
            }
            // 벽걸이 에어컨 실외기 (4m 위 → 사람 가림과 무관), 골목·옆면 위주
            var acMat = CityMaterials.Flat("AcUnit", new Color(0.86f, 0.86f, 0.84f), 0.35f);
            var acFan = CityMaterials.Flat("AcFan", new Color(0.18f, 0.18f, 0.19f), 0.3f);
            for (int f = 0; f < 4 && s.Kit != Apt && s.Kit != School; f++)
            {
                FaceFrame(s, f, out var n, out var r, out var o, out float L);
                float a = FacadeStart(s, f), top = FacadeTop(s, a);
                int floors = Mathf.RoundToInt((top - a) / Floor);
                int bays = Mathf.Max(1, Mathf.RoundToInt(L / Bay));
                float bw = L / bays;
                for (int fl = 0; fl < floors; fl++)
                    for (int b = 0; b < bays; b++)
                    {
                        uint h = (uint)StableHash.Fnv1a($"{s.Id}/ac/{f}/{fl}/{b}");
                        if (h % 100 >= (s.ShopFace[f] ? 12u : 22u)) continue;
                        float y = a + fl * Floor + 0.15f;
                        if (y < 4.2f) continue;
                        // 창 아래가 아니라 칸 경계(벽) 쪽에 붙임
                        float x = b * bw + (h % 2 == 0 ? 0.32f : bw - 0.32f);
                        var c = o + r * x + n * 0.16f + Vector3.up * (y + 0.3f);
                        var size = Abs(r * 0.5f) + Abs(n * 0.3f) + Vector3.up * 0.6f;
                        det.Box(c, size, acMat, nn => MeterRect(nn, size));
                        det.Face(o + r * (x - 0.17f) + n * 0.311f + Vector3.up * (y + 0.13f), r * 0.34f, Vector3.up * 0.34f, n, Vector2.zero, Vector2.one, acFan);
                    }
            }
            // 화강석 걸레받이 (상가 정면 제외, 0.5m)
            var plinth = CityMaterials.TexM("Plinth", "Concrete049", 1.2f, new Color(0.72f, 0.70f, 0.68f), new Color(0.45f, 0.44f, 0.42f));
            for (int f = 0; f < 4; f++)
            {
                if (s.ShopFace[f]) continue;
                FaceFrame(s, f, out var n, out var r, out var o, out float L);
                det.Face(o + n * 0.02f, r * L, Vector3.up * 0.5f, n, Vector2.zero, new Vector2(L, 0.5f), plinth);
            }
            // 아파트 옆면: 모서리 쪽 세로 색 띠 (흔한 2색 도장)
            if (s.AptSides)
            {
                var accent = CityMaterials.TexM($"AptAccent_{s.Hash % 3}", "Plaster005", 3f,
                    new[] { new Color(0.62f, 0.72f, 0.80f), new Color(0.80f, 0.70f, 0.60f), new Color(0.66f, 0.76f, 0.66f) }[s.Hash % 3],
                    new Color(0.6f, 0.7f, 0.8f));
                for (int f = 2; f < 4; f++)
                {
                    FaceFrame(s, f, out var n, out var r, out var o, out float L);
                    float bw2 = 2.6f, x0 = f == 2 ? 0f : L - bw2;
                    det.Face(o + r * x0 + n * 0.015f + Vector3.up * 0.5f, r * bw2, Vector3.up * (s.H - 0.5f), n, new Vector2(0, 0.5f), new Vector2(bw2, s.H), accent);
                }
            }
            // 옥상 난간 (0.8m) + 계단실
            const float pt = 0.25f, phgt = 0.8f;
            float hx = s.SX / 2, hz = s.SZ / 2;
            det.Box(new Vector3(0, s.H + phgt / 2, hz - pt / 2), new Vector3(s.SX, phgt, pt), wall, n => MeterRect(n, new Vector3(s.SX, phgt, pt)));
            det.Box(new Vector3(0, s.H + phgt / 2, -hz + pt / 2), new Vector3(s.SX, phgt, pt), wall, n => MeterRect(n, new Vector3(s.SX, phgt, pt)));
            det.Box(new Vector3(hx - pt / 2, s.H + phgt / 2, 0), new Vector3(pt, phgt, s.SZ - 2 * pt), wall, n => MeterRect(n, new Vector3(pt, phgt, s.SZ)));
            det.Box(new Vector3(-hx + pt / 2, s.H + phgt / 2, 0), new Vector3(pt, phgt, s.SZ - 2 * pt), wall, n => MeterRect(n, new Vector3(pt, phgt, s.SZ)));
            if (s.H > 9f)
            {
                var size = new Vector3(3.2f, 2.6f, 3.8f);
                var c = new Vector3((H01(s.Hash, 2) - 0.5f) * (s.SX - 5f), s.H + size.y / 2, (H01(s.Hash, 3) - 0.5f) * (s.SZ - 6f));
                det.Box(c, size, wall, n => MeterRect(n, size));
            }
        }

        static Vector3 Abs(Vector3 v) => new Vector3(Mathf.Abs(v.x), Mathf.Abs(v.y), Mathf.Abs(v.z));

        // ---------------------------------------------------------------- 도시 바깥 배경 건물 (걸을 수 있는 영역 밖 → GT·NavMesh 무관)
        public static void BuildSkyline(Transform env)
        {
            var root = new GameObject("Skyline").transform;
            root.SetParent(env, false);
            float near = CityLayout.OuterWalkEdge + 3f;
            int idx = 0;
            // 북·남 줄은 x 전체, 동·서 줄은 모서리를 피해 z 안쪽만
            var sides = new[] { (dir: Vector3.forward, yaw: 180f), (dir: Vector3.back, yaw: 0f), (dir: Vector3.right, yaw: 270f), (dir: Vector3.left, yaw: 90f) };
            foreach (var side in sides)
            {
                bool ns = Mathf.Abs(side.dir.z) > 0.5f;
                float a = ns ? -128f : -(near - 1f), bEnd = ns ? 128f : near - 1f;
                Vector3 along = ns ? Vector3.right : Vector3.forward;
                float t = a;
                while (t < bEnd - 8f)
                {
                    uint h = (uint)StableHash.Fnv1a($"SKY{idx}");
                    float w = Mathf.Min(12f + 10f * H01(h, 0), bEnd - t);
                    float d = 14f + 8f * H01(h, 1);
                    float r = H01(h, 2);
                    string cat = r < 0.35f ? "apartment" : (r < 0.6f ? "office" : (r < 0.8f ? "residential" : "shop"));
                    float ht = cat == "apartment" ? 30f + 16f * H01(h, 3) : (cat == "office" ? 18f + 22f * H01(h, 3) : 8f + 10f * H01(h, 3));
                    if (side.dir.z < -0.5f)   // 남쪽 줄은 낮게 (전경 카메라가 남쪽 위에서 내려다봄)
                    {
                        cat = r < 0.5f ? "residential" : "shop";
                        ht = 7f + 8f * H01(h, 3);
                    }
                    var go = new GameObject($"Sky_{idx}_{cat}");
                    go.transform.SetParent(root, false);
                    go.transform.position = along * (t + w / 2) + side.dir * (near + d / 2) + Vector3.up * -0.1f;
                    go.transform.rotation = Quaternion.Euler(0, side.yaw, 0);
                    var s = StyleFor($"SKY{idx}", cat, w, d, ht);
                    if (s.HasShops) s.ShopFace[0] = true;
                    var mb = new MeshBuilder();
                    AddBody(mb, s, p => p);
                    AddDetails(mb, s);
                    go.AddComponent<MeshFilter>().sharedMesh = mb.ToMesh("Sky", out var mats);
                    go.AddComponent<MeshRenderer>().sharedMaterials = mats;
                    GameObjectUtility.SetStaticEditorFlags(go, StaticEditorFlags.BatchingStatic);
                    t += w + 2f + 4f * H01(h, 4);
                    idx++;
                }
            }
        }
    }
}
