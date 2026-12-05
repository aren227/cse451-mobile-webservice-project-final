// 정적 메시 걷기 흉내: 걸음마다 위아래 2~3cm, 좌우 흔들림·약간 앞으로 기울임. 속도에 비례, 멈추면 서서히 0
// 모델을 담은 자식 Transform("Visual")에 붙인다 (루트는 NavMeshAgent가 움직임)
using UnityEngine;

namespace CSE451
{
    public class WalkBob : MonoBehaviour
    {
        public float bobHeight = 0.025f;    // m
        public float swayDeg = 2.0f;        // 좌우 기울기 (2걸음 주기)
        public float leanDeg = 2.5f;        // 걸을 때 앞으로 기울기
        public float stepLength = 0.65f;    // 한 걸음 (m) → 걸음 빈도 = 속도 / 걸음 길이
        public float refSpeed = 1.2f;       // 이 속도에서 효과 100%

        Vector3 _basePos;
        Quaternion _baseRot;
        float _steps, _k;
        PersonAgent _pa;

        void Awake()
        {
            _basePos = transform.localPosition;
            _baseRot = transform.localRotation;
            _pa = GetComponentInParent<PersonAgent>();
        }

        void LateUpdate()
        {
            float v = _pa != null ? _pa.Speed : 0f;
            float dt = Time.deltaTime;
            _k = Mathf.MoveTowards(_k, Mathf.Clamp01(v / refSpeed), dt * 3f);
            _steps += v / Mathf.Max(0.2f, stepLength) * dt;
            float y = bobHeight * _k * (0.5f - 0.5f * Mathf.Cos(_steps * Mathf.PI * 2f));
            float roll = swayDeg * _k * Mathf.Sin(_steps * Mathf.PI);
            transform.localPosition = _basePos + Vector3.up * y;
            transform.localRotation = _baseRot * Quaternion.Euler(leanDeg * _k, 0f, roll);
        }
    }
}
