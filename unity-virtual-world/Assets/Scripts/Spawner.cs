// 스포너: 시나리오의 인물을 한 번씩만 배치 (Assets/Characters/<pid>/<pid>.prefab 있으면 사용, 없으면 자리표시 마네킹)
// 타깃 = 지정 경로, 헷갈리는 인물 = 타깃 경로 일부를 타깃 도착 예정 시각 ±jitter에 지나가게, 나머지 = 배회
using System;
using System.Collections.Generic;
using System.Linq;
using CSE451.Core;
using UnityEngine;
using UnityEngine.AI;
#if UNITY_EDITOR
using UnityEditor;
#endif

namespace CSE451
{
    public class Spawner : MonoBehaviour
    {
        [Serializable]
        public class PrefabOverride
        {
            public string pid;
            public GameObject prefab;
        }

        [Tooltip("pid별 프리팹 직접 지정 (비우면 Assets/Characters/<pid>/<pid>.prefab 검색)")]
        public List<PrefabOverride> prefabOverrides = new List<PrefabOverride>();
        public string characterFolder = "Assets/Characters";
        [Tooltip("프리팹이 없으면 자리표시 마네킹 사용")]
        public bool usePlaceholderIfMissing = true;
        [Tooltip("true면 프리팹이 있어도 마네킹 사용 (색 테스트용)")]
        public bool forcePlaceholders;
        public float agentRadius = 0.28f;

        public sealed class Plan
        {
            public PersonEntry Entry;
            public string Mode;           // target / hard_negative / route / wander
            public List<Waypoint> Route = new List<Waypoint>();
            public float StartSec;
            public float Speed;
            public Vector3 SpawnPos;
            // hard negative 전용: route[0] 도착 목표 시각, 타깃의 같은 지점 도착 예정 시각, 그 지점의 타깃 경로 번호
            public float ArriveSec = -1f, TargetEtaSec;
            public int TargetRouteIdx = -1;
            public PersonBehaviour Behaviour;
        }

        public readonly List<Plan> Plans = new List<Plan>();

        public GameObject FindPrefab(string pid)
        {
            if (forcePlaceholders) return null;
            foreach (var o in prefabOverrides) if (o != null && o.pid == pid && o.prefab != null) return o.prefab;
#if UNITY_EDITOR
            var p = AssetDatabase.LoadAssetAtPath<GameObject>($"{characterFolder}/{pid}/{pid}.prefab");
            if (p != null) return p;
#endif
            return null;
        }

        // Unity 가짜 null 때문에 ?? 대신 명시적 비교
        public static T GetOrAdd<T>(GameObject go) where T : Component
        {
            var c = go.GetComponent<T>();
            if (c == null) c = go.AddComponent<T>();
            return c;
        }

        public static float PathLength(Vector3 a, Vector3 b)
        {
            var path = new NavMeshPath();
            if (NavMesh.SamplePosition(a, out var ha, 3f, NavMesh.AllAreas) && NavMesh.SamplePosition(b, out var hb, 3f, NavMesh.AllAreas)
                && NavMesh.CalculatePath(ha.position, hb.position, NavMesh.AllAreas, path) && path.status == NavMeshPathStatus.PathComplete)
            {
                float len = 0;
                for (int i = 1; i < path.corners.Length; i++) len += Vector3.Distance(path.corners[i - 1], path.corners[i]);
                return len;
            }
            return Vector3.Distance(a, b) * 1.3f;
        }

        static Vector3 OnNav(Vector3 p, float r = 3f) =>
            NavMesh.SamplePosition(p, out var h, r, NavMesh.AllAreas) ? h.position : p;

        public List<PersonAgent> SpawnAll(ScenarioConfig sc, PersonCatalogData cat, Dictionary<string, Waypoint> wps, Action<string> log)
        {
            Plans.Clear();
            var result = new List<PersonAgent>();
            var persons = cat.Select(sc, log);
            var all = wps.Values.Distinct().OrderBy(w => w.id, StringComparer.Ordinal).ToArray();
            if (all.Length == 0) throw new InvalidOperationException("씬에 Waypoint가 없음 (CSE451/Build City Blockout 먼저)");

            Waypoint Resolve(string key)
            {
                if (wps.TryGetValue(key, out var w)) return w;
                log?.Invoke("알 수 없는 웨이포인트: " + key);
                return null;
            }

            // 타깃 경로와 도착 예정 시각(ETA)
            var targetRoute = sc.TargetRoute.Select(Resolve).Where(w => w != null).ToList();
            var trng = StableHash.Rng(sc.Seed, "target");
            float tSpeed = sc.TargetSpeed ?? new FloatRange(0.7f, 0.9f).Sample(trng);
            float meanPause = (sc.TargetPauseSec.Min + sc.TargetPauseSec.Max) * 0.5f;
            var eta = new List<float>();
            for (int i = 0; i < targetRoute.Count; i++)
            {
                if (i == 0) { eta.Add(sc.TargetStartSec); continue; }
                eta.Add(eta[i - 1] + meanPause + PathLength(targetRoute[i - 1].Position, targetRoute[i].Position) / tSpeed);
            }
            if (targetRoute.Count > 0)
                log?.Invoke($"타깃 {sc.Target}: 속도 {tSpeed:F2} m/s, 경로 {string.Join(" → ", targetRoute.Select((w, i) => $"{w.id}@{eta[i]:F0}s"))}");
            else log?.Invoke("target_route가 비어 있음 → 타깃도 배회");

            // 일반 인물 스폰 위치: 웨이포인트를 섞어서 돌아가며
            var mrng = new System.Random(sc.Seed);
            var spawnOrder = all.OrderBy(_ => mrng.Next()).ToList();
            int spawnCursor = 0;

            foreach (var e in persons)
            {
                var prng = StableHash.Rng(sc.Seed, e.Pid);
                var plan = new Plan { Entry = e, Speed = sc.WanderSpeed.Sample(prng) };
                Waypoint spawnWp = null;

                if (sc.PersonRoutes.TryGetValue(e.Pid, out var spec))
                {
                    plan.Mode = e.Pid == sc.Target ? "target" : "route";
                    plan.Route = spec.Waypoints.Select(Resolve).Where(w => w != null).ToList();
                    plan.StartSec = spec.StartSec;
                    if (spec.Speed.HasValue) plan.Speed = spec.Speed.Value;
                    spawnWp = plan.Route.FirstOrDefault();
                }
                else if (e.Pid == sc.Target && targetRoute.Count > 0)
                {
                    plan.Mode = "target";
                    plan.Route = targetRoute;
                    plan.StartSec = sc.TargetStartSec;
                    plan.Speed = tSpeed;
                    spawnWp = targetRoute[0];
                }
                else if (e.IsHardNegative && targetRoute.Count >= 2)
                {
                    // 타깃 경로의 연속 2~4개 구간, 30% 확률로 반대 방향
                    int L = targetRoute.Count;
                    int len = Math.Min(L, 2 + prng.Next(3));
                    int k = prng.Next(L - len + 1);
                    var idx = Enumerable.Range(k, len).ToList();
                    if (prng.NextDouble() < 0.3) idx.Reverse();
                    plan.Mode = "hard_negative";
                    plan.Route = idx.Select(i => targetRoute[i]).ToList();
                    // route[0] 도착 목표 = 타깃 도착 예정 시각 ± jitter (0초 앞으로는 안 감)
                    plan.TargetRouteIdx = idx[0];
                    plan.TargetEtaSec = eta[idx[0]];
                    plan.ArriveSec = HardNegativeTiming.ArriveSec(eta[idx[0]], sc.HardNegativeJitterSec, prng.NextDouble());
                    // 경로 시작점에서 20~70m 떨어진 웨이포인트에서 출발. 도착 목표 시각 안에 걸어갈 수 있는 곳만
                    // (시작 전에는 배회하다가 PersonBehaviour가 남은 거리로 출발 시각을 판단)
                    var first = plan.Route[0].Position;
                    float speed = plan.Speed;
                    var cands = all.Where(w =>
                    {
                        float d = Vector3.Distance(w.Position, first);
                        return d >= 20f && d <= 70f && PathLength(w.Position, first) / (speed * HardNegativeTiming.SpeedFactor) <= plan.ArriveSec;
                    }).ToList();
                    spawnWp = cands.Count > 0 ? cands[prng.Next(cands.Count)] : plan.Route[0]; // 갈 시간이 없으면 시작점 근처
                }
                else plan.Mode = "wander";

                if (spawnWp == null) spawnWp = spawnOrder[spawnCursor++ % spawnOrder.Count];
                float scatter = plan.Mode == "target" ? 0f : 1.5f;
                double ang = prng.NextDouble() * Math.PI * 2;
                plan.SpawnPos = OnNav(spawnWp.Position + new Vector3((float)Math.Cos(ang), 0, (float)Math.Sin(ang)) * scatter);
                Plans.Add(plan);

                var pa = SpawnOne(e, plan.SpawnPos, Quaternion.Euler(0, (float)(prng.NextDouble() * 360.0), 0), log);
                if (pa == null) continue;
                ConfigureAgent(pa, plan, sc, prng, all);
                result.Add(pa);
                string when = plan.ArriveSec >= 0 ? $"arrive≈{plan.ArriveSec:F0}s (타깃 예정 {plan.TargetEtaSec:F0}s)" : $"start={plan.StartSec:F0}s";
                log?.Invoke($"  {e.Pid} ({e.Role}) {plan.Mode} spawn={spawnWp.id} speed={plan.Speed:F2}" +
                            (plan.Route.Count > 0 ? $" route[{string.Join(",", plan.Route.Select(w => w.id))}] {when}" : ""));
            }
            return result;
        }

        PersonAgent SpawnOne(PersonEntry e, Vector3 pos, Quaternion rot, Action<string> log)
        {
            PersonAgent pa;
            var prefab = FindPrefab(e.Pid);
            if (prefab != null)
            {
                var go = Instantiate(prefab, pos, rot);
                go.name = e.Pid;
                pa = GetOrAdd<PersonAgent>(go);
                pa.pid = e.Pid;
                pa.role = e.Role;
                pa.attributesJson = e.Attributes.ToString(Newtonsoft.Json.Formatting.None);
            }
            else if (usePlaceholderIfMissing)
            {
                pa = PlaceholderMannequin.Build(e, pos, rot);
            }
            else
            {
                log?.Invoke($"{e.Pid}: 프리팹 없음 → 건너뜀");
                return null;
            }
            pa.transform.SetParent(transform, true);
            // 걷기 흔들림: 프리팹에 없으면 모델 자식에 붙임
            if (pa.GetComponentInChildren<WalkBob>() == null && pa.transform.childCount > 0)
                pa.transform.GetChild(0).gameObject.AddComponent<WalkBob>();
            pa.Init();
            // 가림 판정용 몸통 캡슐: 모델의 실제 몸통 폭·깊이로 크기를 맞춤 (Init이 계산한 occluderRadius)
            var cc = GetOrAdd<CapsuleCollider>(pa.gameObject);
            cc.height = pa.height;
            cc.radius = pa.occluderRadius > 0 ? pa.occluderRadius : 0.2f;
            cc.center = new Vector3(0, pa.height * 0.5f, 0);
            return pa;
        }

        void ConfigureAgent(PersonAgent pa, Plan plan, ScenarioConfig sc, System.Random prng, Waypoint[] all)
        {
            var agent = GetOrAdd<NavMeshAgent>(pa.gameObject);
            agent.radius = agentRadius;
            agent.height = Mathf.Max(1.0f, pa.height);
            agent.baseOffset = 0f;
            agent.speed = plan.Speed;
            agent.acceleration = 6f;
            agent.angularSpeed = 300f;
            agent.stoppingDistance = 0.3f;
            agent.autoBraking = true;
            agent.obstacleAvoidanceType = ObstacleAvoidanceType.MedQualityObstacleAvoidance;
            agent.avoidancePriority = 20 + prng.Next(60);
            if (!agent.isOnNavMesh) agent.Warp(plan.SpawnPos);

            var b = GetOrAdd<PersonBehaviour>(pa.gameObject);
            plan.Behaviour = b;
            b.Setup(prng, all);
            b.walkSpeed = plan.Speed;
            b.pauseSec = sc.WanderPauseSec;
            b.pauseProb = sc.WanderPauseProb;
            b.route = plan.Route;
            b.routeStartSec = plan.StartSec;
            b.routeArriveSec = plan.ArriveSec;
            b.routeSpeed = plan.Speed;
            switch (plan.Mode)
            {
                case "target":
                    b.routePauseSec = sc.TargetPauseSec;
                    b.idleBeforeRoute = true;
                    b.stayAfterRoute = sc.TargetAfter != "wander";
                    break;
                case "hard_negative":
                    b.routePauseSec = new FloatRange(1f, 5f);
                    b.idleBeforeRoute = false;
                    b.stayAfterRoute = false;
                    break;
                case "route":
                    var spec = sc.PersonRoutes[pa.pid];
                    b.routePauseSec = spec.PauseSec ?? new FloatRange(2f, 6f);
                    b.idleBeforeRoute = false;
                    b.stayAfterRoute = spec.After == "stay";
                    break;
            }
        }
    }
}
