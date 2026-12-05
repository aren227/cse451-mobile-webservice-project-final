// 자리표시 마네킹 팔다리 흔들기 (속도 비례, 애니메이션 대신)
using UnityEngine;

namespace CSE451
{
    // 마네킹 걷기 흔들기 (속도 비례)
    public class PlaceholderWalkAnim : MonoBehaviour
    {
        public Transform[] hips, knees, shoulders, elbows;
        public Transform pelvis;
        public float strideLength = 1.1f;
        public int caneSide = -1; // 지팡이 든 쪽(0/1)은 팔을 덜 흔듦
        public float stoop;
        float _phase;
        PersonAgent _pa;

        void Awake() => _pa = GetComponent<PersonAgent>();

        void LateUpdate()
        {
            float v = _pa != null ? _pa.Speed : 0f;
            float k = Mathf.Clamp01(v / 1.3f);
            _phase += v / Mathf.Max(0.3f, strideLength) * Mathf.PI * 2f * Time.deltaTime;
            float s = Mathf.Sin(_phase);
            float legAmp = 28f * k, armAmp = 22f * k;
            for (int i = 0; i < 2; i++)
            {
                float sign = i == 0 ? 1 : -1;
                if (hips != null && hips[i] != null) hips[i].localRotation = Quaternion.Euler(sign * s * legAmp, 0, 0);
                float kb = Mathf.Max(0, -sign * s) * legAmp * 1.2f + 3f * k;
                if (knees != null && knees[i] != null) knees[i].localRotation = Quaternion.Euler(kb, 0, 0);
                float a = (i == caneSide ? 0.3f : 1f) * armAmp;
                if (shoulders != null && shoulders[i] != null) shoulders[i].localRotation = Quaternion.Euler(-sign * s * a, 0, sign * -4f);
                if (elbows != null && elbows[i] != null) elbows[i].localRotation = Quaternion.Euler(-10f - 10f * k, 0, 0);
            }
            if (pelvis != null) pelvis.localRotation = Quaternion.Euler(stoop, 0, 0);
        }
    }
}
