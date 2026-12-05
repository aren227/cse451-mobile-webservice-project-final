// 웨이포인트: 보행자 목적지. isPlace = 매니페스트 places로 내보내는 장소 (한글 이름 + 별칭)
using UnityEngine;
#if UNITY_EDITOR
using UnityEditor;
#endif

namespace CSE451
{
    public class Waypoint : MonoBehaviour
    {
        [Tooltip("시나리오 target_route에서 쓰는 키 (예: park_gate, wp_C3)")]
        public string id = "wp";
        [Tooltip("한글 표시 이름 (장소면 places.name)")]
        public string displayName = "웨이포인트";
        public bool isPlace;
        public string[] aliases = new string[0];
        [Tooltip("배회 목적지로 쓸 때 무작위로 흩뿌리는 반경 (m)")]
        public float radius = 1.0f;

        public Vector3 Position => transform.position;

        void OnDrawGizmos()
        {
            Gizmos.color = isPlace ? new Color(1f, 0.55f, 0f) : new Color(0.2f, 0.8f, 1f);
            Gizmos.DrawSphere(transform.position + Vector3.up * 0.3f, isPlace ? 0.6f : 0.4f);
            Gizmos.DrawWireSphere(transform.position, radius);
#if UNITY_EDITOR
            Handles.Label(transform.position + Vector3.up * 1.5f, $"{id}\n{displayName}");
#endif
        }
    }
}
