// 보행 행동: 배회(무작위 웨이포인트 + 가끔 정지) / 지정 경로(타깃, 헷갈리는 인물). ScenarioClock이 돌 때만 움직임
using System.Collections.Generic;
using CSE451.Core;
using UnityEngine;
using UnityEngine.AI;

namespace CSE451
{
    [RequireComponent(typeof(NavMeshAgent))]
    public class PersonBehaviour : MonoBehaviour
    {
        [Header("배회")]
        public float walkSpeed = 1.3f;
        public FloatRange pauseSec = new FloatRange(3, 10);
        public float pauseProb = 0.6f;

        [Header("경로 (비어 있으면 배회만)")]
        public List<Waypoint> route = new List<Waypoint>();
        public float routeStartSec;
        [Tooltip("0 이상이면 route[0]에 이 시각에 닿도록 남은 거리로 출발 시각을 정함 (hard negative). 음수면 routeStartSec에 출발")]
        public float routeArriveSec = -1f;
        public float routeSpeed = 0.8f;
        public FloatRange routePauseSec = new FloatRange(3, 10);
        public bool idleBeforeRoute;   // true: 시작 전 제자리 대기 (타깃) / false: 시작 전 배회
        public bool stayAfterRoute;    // true: 끝나면 제자리 / false: 다시 배회

        public string StateName => _state.ToString();
        // 경로 웨이포인트마다 실제 도착 시각(초) — run.log 검증용
        public readonly List<float> RouteArrivedSec = new List<float>();

        enum State { Frozen, Idle, Moving, Paused, Done }
        State _state = State.Frozen;
        bool _onRoute, _routeDone;
        int _routeIdx = -1;
        float _pauseUntil;
        float _stuckTime;
        int _failCount;
        Waypoint _lastWp;
        Vector3 _dest;
        float _goToTime;
        float _nextDepartCheck;
        NavMeshAgent _agent;
        System.Random _rng;
        Waypoint[] _all;

        public void Setup(System.Random rng, Waypoint[] all)
        {
            _rng = rng;
            _all = all;
            _agent = GetComponent<NavMeshAgent>();
        }

        float Now => ScenarioClock.Seconds;

        void Update()
        {
            if (_agent == null || !_agent.enabled || !_agent.isOnNavMesh) return;
            if (!ScenarioClock.Running || ScenarioClock.Frame < 0)
            {
                _agent.isStopped = true;
                return;
            }
            if (_state == State.Frozen) _state = State.Idle;

            // 경로 시작 시각이 되면 하던 일을 멈추고 경로로
            if (route.Count > 0 && !_onRoute && !_routeDone && RouteDue())
            {
                _onRoute = true;
                _routeIdx = 0;
                _agent.speed = routeSpeed;
                GoTo(route[0], 0.3f);
                return;
            }

            switch (_state)
            {
                case State.Idle:
                    if (route.Count > 0 && !_onRoute && !_routeDone && idleBeforeRoute) { _agent.isStopped = true; return; }
                    if (_routeDone && stayAfterRoute) { _state = State.Done; return; }
                    PickWander();
                    break;
                case State.Paused:
                    _agent.isStopped = true;
                    if (Now >= _pauseUntil) { _agent.isStopped = false; Advance(); }
                    break;
                case State.Moving:
                    if (Arrived()) { OnArrive(); break; }
                    // 막힘 감지
                    if (_agent.velocity.sqrMagnitude < 0.01f && !_agent.pathPending) _stuckTime += Time.deltaTime; else _stuckTime = 0;
                    if (_stuckTime > 8f || (!_agent.pathPending && _agent.pathStatus == NavMeshPathStatus.PathInvalid))
                    {
                        _stuckTime = 0;
                        _failCount++;
                        if (_onRoute)
                        {
                            if (_failCount > 3) { _failCount = 0; RouteArrivedSec.Add(-1f); Advance(); } // 못 감 = −1
                            else GoTo(route[_routeIdx], 0.3f);
                        }
                        else PickWander();
                    }
                    break;
                case State.Done:
                    _agent.isStopped = true;
                    break;
            }
        }

        // 경로 출발 시각인가. routeArriveSec를 쓰면 1초마다 지금 위치 → route[0] 경로 길이로 판단 (배회 중 어디 있든 제시간 도착)
        bool RouteDue()
        {
            if (routeArriveSec < 0) return Now >= routeStartSec;
            if (Now < _nextDepartCheck) return false;
            _nextDepartCheck = Now + 1f;
            float remaining = Spawner.PathLength(transform.position, route[0].Position);
            return HardNegativeTiming.ShouldDepart(Now, remaining, routeSpeed, routeArriveSec);
        }

        // remainingDistance는 SetDestination 직후 0일 수 있어 실제 거리로 판정
        bool Arrived()
        {
            if (_agent.pathPending) return false;
            Vector3 d = transform.position - _dest;
            d.y = 0;
            if (d.magnitude <= _agent.stoppingDistance + 0.35f) return true;
            // 목적지까지 못 가는 부분 경로: 경로 끝에 닿았으면 도착으로 침
            return _agent.pathStatus == NavMeshPathStatus.PathPartial && Now - _goToTime > 1f
                   && !float.IsInfinity(_agent.remainingDistance) && _agent.remainingDistance <= _agent.stoppingDistance + 0.25f;
        }

        void OnArrive()
        {
            _failCount = 0;
            if (_onRoute)
            {
                RouteArrivedSec.Add(Now);
                bool last = _routeIdx >= route.Count - 1;
                float p = last ? 0f : routePauseSec.Sample(_rng);
                if (p > 0.05f) { _pauseUntil = Now + p; _state = State.Paused; }
                else Advance();
            }
            else
            {
                if (_rng.NextDouble() < pauseProb) { _pauseUntil = Now + pauseSec.Sample(_rng); _state = State.Paused; }
                else Advance();
            }
        }

        // 정지 끝 → 다음 목적지
        void Advance()
        {
            if (_onRoute)
            {
                _routeIdx++;
                if (_routeIdx >= route.Count)
                {
                    _onRoute = false;
                    _routeDone = true;
                    _agent.speed = walkSpeed;
                    if (stayAfterRoute) { _agent.isStopped = true; _state = State.Done; }
                    else PickWander();
                    return;
                }
                GoTo(route[_routeIdx], 0.3f);
            }
            else PickWander();
        }

        void PickWander()
        {
            if (_all == null || _all.Length == 0) { _state = State.Done; return; }
            _agent.speed = walkSpeed;
            Waypoint wp = null;
            for (int i = 0; i < 6; i++)
            {
                wp = _all[_rng.Next(_all.Length)];
                if (wp != _lastWp && (wp.Position - transform.position).sqrMagnitude > 9f) break;
            }
            GoTo(wp, wp.radius);
        }

        void GoTo(Waypoint wp, float scatter)
        {
            _lastWp = wp;
            Vector3 target = wp.Position;
            if (scatter > 0.01f)
            {
                double a = _rng.NextDouble() * Mathf.PI * 2, r = System.Math.Sqrt(_rng.NextDouble()) * scatter;
                target += new Vector3((float)(System.Math.Cos(a) * r), 0, (float)(System.Math.Sin(a) * r));
            }
            if (NavMesh.SamplePosition(target, out var hit, 3f, NavMesh.AllAreas)) target = hit.position;
            _agent.isStopped = false;
            _dest = target;
            _goToTime = Now;
            _agent.SetDestination(target);
            _stuckTime = 0;
            _state = State.Moving;
        }
    }
}
