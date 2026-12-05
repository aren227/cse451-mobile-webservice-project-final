// 자리표시 마네킹: 실제 캐릭터가 없을 때 프리미티브로 인상착의(상·하의 색, 모자, 가방, 지팡이/우산)를 흉내
// GT 샘플 점(머리·어깨·팔꿈치·손·골반·무릎·발목)을 함께 만든다.
using System.Collections.Generic;
using CSE451.Core;
using UnityEngine;

namespace CSE451
{
    public static class PlaceholderMannequin
    {
        static readonly Dictionary<Color, Material> MatCache = new Dictionary<Color, Material>();
        static readonly Color Skin = new Color(0.87f, 0.70f, 0.58f);

        public static Material Mat(Color c)
        {
            if (MatCache.TryGetValue(c, out var m) && m != null) return m;
            var sh = Shader.Find("Universal Render Pipeline/Lit");
            if (sh == null) sh = Shader.Find("Standard");
            m = new Material(sh) { name = "Mannequin_" + ColorUtility.ToHtmlStringRGB(c) };
            if (m.HasProperty("_BaseColor")) m.SetColor("_BaseColor", c);
            if (m.HasProperty("_Color")) m.SetColor("_Color", c);
            if (m.HasProperty("_Smoothness")) m.SetFloat("_Smoothness", 0.25f);
            MatCache[c] = m;
            return m;
        }

        static Color AttrColor(string name)
        {
            AttributeColors.Get(name, out float r, out float g, out float b);
            return new Color(r, g, b);
        }

        // 목표 키 (실제 캐릭터 프리팹 정규화와 같은 표)
        public static float HeightFor(PersonEntry e) => HeightFor(e.Attr("age_group"), e.Attr("gender"));

        public static float HeightFor(string age, string gender)
        {
            bool f = gender == "female";
            switch (age)
            {
                case "child": return 1.25f;
                case "senior": return f ? 1.52f : 1.62f;
                default: return f ? 1.60f : 1.70f;
            }
        }

        static GameObject Prim(PrimitiveType t, string name, Transform parent, Vector3 localPos, Vector3 scale, Color c)
        {
            var go = GameObject.CreatePrimitive(t);
            go.name = name;
            var col = go.GetComponent<Collider>();
            if (col != null) Object.Destroy(col);
            go.transform.SetParent(parent, false);
            go.transform.localPosition = localPos;
            go.transform.localScale = scale;
            var r = go.GetComponent<Renderer>();
            r.sharedMaterial = Mat(c);
            return go;
        }

        static Transform Node(string name, Transform parent, Vector3 localPos)
        {
            var t = new GameObject(name).transform;
            t.SetParent(parent, false);
            t.localPosition = localPos;
            return t;
        }

        // 루트(위치 = 발바닥)에 PersonAgent를 붙여 반환. NavMeshAgent·행동은 Spawner가 붙임
        public static PersonAgent Build(PersonEntry e, Vector3 position, Quaternion rotation)
        {
            float H = HeightFor(e);
            var root = new GameObject(e.Pid);
            root.transform.SetPositionAndRotation(position, rotation);
            var model = Node("Mannequin", root.transform, Vector3.zero);

            string topType = e.Attr("top_type") ?? "jacket", bottomType = e.Attr("bottom_type") ?? "pants";
            Color top = AttrColor(e.Attr("top_color"));
            AttributeColors.GetBottom(bottomType, e.Attr("bottom_color"), out float br, out float bg, out float bb);
            Color bottom = new Color(br, bg, bb);
            bool senior = e.Attr("age_group") == "senior";
            Color hair = senior ? new Color(0.72f, 0.72f, 0.70f) : new Color(0.12f, 0.08f, 0.06f);
            float bulk = topType == "padding" ? 1.18f : (topType == "coat" ? 1.08f : 1f);

            float hipY = 0.50f * H, shoulderY = 0.815f * H, neckY = 0.845f * H, headY = 0.915f * H;
            float headR = 0.068f * H;
            float hipW = 0.055f * H, shW = 0.115f * H * (bulk > 1.1f ? 1.06f : 1f);
            float legD = 0.075f * H, armD = 0.055f * H * bulk;
            float thigh = 0.235f * H, shin = 0.225f * H, upperArm = 0.17f * H, foreArm = 0.16f * H;

            var pelvis = Node("Pelvis", model, new Vector3(0, hipY, 0));
            // 몸통
            float torsoLen = shoulderY - hipY + 0.03f * H;
            Prim(PrimitiveType.Capsule, "Torso", pelvis, new Vector3(0, torsoLen * 0.5f, 0),
                new Vector3(0.21f * H * bulk, torsoLen * 0.5f, 0.13f * H * bulk), top);
            if (topType == "coat" || (topType == "padding" && e.Attr("gender") == "female"))
                Prim(PrimitiveType.Cylinder, "CoatSkirt", pelvis, new Vector3(0, -0.07f * H, 0),
                    new Vector3(0.2f * H * bulk, 0.08f * H, 0.135f * H * bulk), top);
            if (bottomType == "skirt")
                Prim(PrimitiveType.Cylinder, "Skirt", pelvis, new Vector3(0, -0.09f * H, 0),
                    new Vector3(0.2f * H, 0.1f * H, 0.15f * H), bottom);

            // 다리
            var gtPts = new List<Transform>();
            var feet = new List<Transform>();
            Transform[] hips = new Transform[2], knees = new Transform[2], shoulders = new Transform[2], elbows = new Transform[2], hands = new Transform[2];
            for (int s = 0; s < 2; s++)
            {
                float sx = s == 0 ? -1 : 1;
                string side = s == 0 ? "L" : "R";
                var hip = Node("Hip" + side, pelvis, new Vector3(sx * hipW, 0, 0));
                bool thighCloth = bottomType != "skirt";
                Prim(PrimitiveType.Capsule, "Thigh" + side, hip, new Vector3(0, -thigh * 0.5f, 0),
                    new Vector3(legD, thigh * 0.5f + legD * 0.3f, legD), thighCloth ? bottom : Skin);
                var knee = Node("Knee" + side, hip, new Vector3(0, -thigh, 0));
                bool shinCloth = bottomType == "pants" || bottomType == "jeans";
                Prim(PrimitiveType.Capsule, "Shin" + side, knee, new Vector3(0, -shin * 0.5f, 0),
                    new Vector3(legD * 0.9f, shin * 0.5f + legD * 0.3f, legD * 0.9f), shinCloth ? bottom : Skin);
                var ankle = Node("Ankle" + side, knee, new Vector3(0, -shin, 0));
                Prim(PrimitiveType.Cube, "Shoe" + side, ankle, new Vector3(0, -0.02f * H, 0.03f * H),
                    new Vector3(0.06f * H, 0.035f * H, 0.15f * H), new Color(0.1f, 0.1f, 0.1f));
                var toe = Node("Toe" + side, ankle, new Vector3(0, -0.035f * H, 0.1f * H));
                hips[s] = hip; knees[s] = knee;
                feet.Add(ankle); feet.Add(toe);

                // 팔
                var sh = Node("Shoulder" + side, pelvis, new Vector3(sx * shW, shoulderY - hipY, 0));
                Prim(PrimitiveType.Capsule, "UpperArm" + side, sh, new Vector3(0, -upperArm * 0.5f, 0),
                    new Vector3(armD, upperArm * 0.5f + armD * 0.3f, armD), top);
                var el = Node("Elbow" + side, sh, new Vector3(0, -upperArm, 0));
                Prim(PrimitiveType.Capsule, "ForeArm" + side, el, new Vector3(0, -foreArm * 0.5f, 0),
                    new Vector3(armD * 0.9f, foreArm * 0.5f + armD * 0.3f, armD * 0.9f), topType == "tshirt" ? Skin : top);
                var hand = Node("Hand" + side, el, new Vector3(0, -foreArm, 0));
                Prim(PrimitiveType.Sphere, "HandMesh" + side, hand, Vector3.zero, Vector3.one * 0.05f * H, Skin);
                shoulders[s] = sh; elbows[s] = el; hands[s] = hand;
            }

            // 머리
            var neck = Node("Neck", pelvis, new Vector3(0, neckY - hipY, 0));
            Prim(PrimitiveType.Cylinder, "NeckMesh", neck, Vector3.zero, new Vector3(0.05f * H, 0.025f * H, 0.05f * H), Skin);
            var head = Node("Head", pelvis, new Vector3(0, headY - hipY, 0));
            Prim(PrimitiveType.Sphere, "HeadMesh", head, Vector3.zero, new Vector3(headR * 1.8f, headR * 2.1f, headR * 1.95f), Skin);
            Prim(PrimitiveType.Sphere, "Hair", head, new Vector3(0, headR * 0.35f, -headR * 0.15f),
                new Vector3(headR * 1.95f, headR * 1.6f, headR * 2.0f), hair);
            var headTop = Node("HeadTop", head, new Vector3(0, headR * 1.05f, 0));
            var chest = Node("Chest", pelvis, new Vector3(0, (shoulderY - hipY) * 0.65f, 0));

            switch (e.Attr("hat"))
            {
                case "cap":
                    Prim(PrimitiveType.Sphere, "Cap", head, new Vector3(0, headR * 0.55f, 0), new Vector3(headR * 2.05f, headR * 1.2f, headR * 2.05f), new Color(0.1f, 0.12f, 0.2f));
                    Prim(PrimitiveType.Cube, "CapBrim", head, new Vector3(0, headR * 0.5f, headR * 1.15f), new Vector3(headR * 1.5f, headR * 0.12f, headR * 0.9f), new Color(0.1f, 0.12f, 0.2f));
                    headTop.localPosition = new Vector3(0, headR * 1.15f, 0);
                    break;
                case "beanie":
                    Prim(PrimitiveType.Sphere, "Beanie", head, new Vector3(0, headR * 0.55f, 0), new Vector3(headR * 2.1f, headR * 1.6f, headR * 2.1f), new Color(0.25f, 0.25f, 0.28f));
                    headTop.localPosition = new Vector3(0, headR * 1.35f, 0);
                    break;
                case "hat":
                    Prim(PrimitiveType.Cylinder, "HatBrim", head, new Vector3(0, headR * 0.75f, 0), new Vector3(headR * 3.0f, headR * 0.06f, headR * 3.0f), new Color(0.35f, 0.25f, 0.15f));
                    Prim(PrimitiveType.Cylinder, "HatCrown", head, new Vector3(0, headR * 1.1f, 0), new Vector3(headR * 1.9f, headR * 0.4f, headR * 1.9f), new Color(0.35f, 0.25f, 0.15f));
                    headTop.localPosition = new Vector3(0, headR * 1.5f, 0);
                    break;
            }

            // 가방
            var bagColor = new Color(0.12f, 0.12f, 0.14f);
            switch (e.Attr("bag"))
            {
                case "backpack":
                    Prim(PrimitiveType.Cube, "Backpack", pelvis, new Vector3(0, (shoulderY - hipY) * 0.55f, -0.1f * H * bulk),
                        new Vector3(0.18f * H, 0.2f * H, 0.08f * H), new Color(0.15f, 0.18f, 0.25f));
                    break;
                case "shoulder":
                    Prim(PrimitiveType.Cube, "ShoulderBag", pelvis, new Vector3(0.13f * H * bulk, 0.02f * H, 0),
                        new Vector3(0.04f * H, 0.1f * H, 0.13f * H), bagColor);
                    Prim(PrimitiveType.Cube, "Strap", pelvis, new Vector3(0, (shoulderY - hipY) * 0.5f, 0.07f * H * bulk),
                        new Vector3(0.012f * H, 0.38f * H, 0.012f * H), bagColor).transform.localRotation = Quaternion.Euler(0, 0, 35);
                    break;
                case "handbag":
                    Prim(PrimitiveType.Cube, "Handbag", hands[0], new Vector3(0, -0.06f * H, 0),
                        new Vector3(0.05f * H, 0.1f * H, 0.15f * H), new Color(0.45f, 0.28f, 0.15f));
                    break;
                case "suitcase":
                    var sc = Prim(PrimitiveType.Cube, "Suitcase", model, new Vector3(0.28f * H, 0.17f * H, -0.12f * H),
                        new Vector3(0.12f * H, 0.3f * H, 0.24f * H), new Color(0.2f, 0.22f, 0.26f));
                    Prim(PrimitiveType.Cube, "Handle", sc.transform, new Vector3(0, 0.75f, 0), new Vector3(0.15f, 0.6f, 0.15f), new Color(0.3f, 0.3f, 0.3f));
                    break;
            }
            // 소지품
            switch (e.Attr("carry"))
            {
                case "cane":
                    float caneLen = hipY + 0.02f * H;
                    Prim(PrimitiveType.Cylinder, "Cane", hands[1], new Vector3(0, -caneLen * 0.5f + 0.02f * H, 0.03f * H),
                        new Vector3(0.022f, caneLen * 0.5f, 0.022f), new Color(0.35f, 0.22f, 0.1f));
                    break;
                case "umbrella":
                    Prim(PrimitiveType.Cylinder, "Umbrella", hands[0], new Vector3(0, -0.22f * H, 0.02f * H),
                        new Vector3(0.045f, 0.25f * H, 0.045f), new Color(0.15f, 0.15f, 0.35f));
                    break;
            }

            var pa = root.AddComponent<PersonAgent>();
            pa.pid = e.Pid;
            pa.role = e.Role;
            pa.attributesJson = e.Attributes.ToString(Newtonsoft.Json.Formatting.None);
            pa.height = H;
            // GT 점은 실제 캐릭터와 같은 방식: PersonAgent.Init()이 프리미티브 정점을 샘플 (팔다리 흔들림도 따라감)
            model.gameObject.AddComponent<WalkBob>();

            var anim = root.AddComponent<PlaceholderWalkAnim>();
            anim.hips = hips; anim.knees = knees; anim.shoulders = shoulders; anim.elbows = elbows;
            anim.strideLength = 0.42f * H * 1.6f;
            anim.caneSide = e.Attr("carry") == "cane" ? 1 : -1;
            anim.stoop = senior ? 6f : 0f;
            anim.pelvis = pelvis;
            return pa;
        }
    }
}
