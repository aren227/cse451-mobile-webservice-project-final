// 건물 자리(슬롯): 지금은 박스 자리표시, 나중에 gen-AI 건물 프리팹으로 교체 (메뉴 CSE451/Apply Building Prefabs)
using UnityEngine;

namespace CSE451
{
    public class BuildingSlot : MonoBehaviour
    {
        public string slotId;
        [Tooltip("apartment, office, school, market, convenience, cafe, shop, clinic, station, community_center, residential, truck, car")]
        public string category = "residential";
        [Tooltip("바닥 크기 (x, z) m")]
        public Vector2 footprint = new Vector2(15, 15);
        public float height = 12f;
        [Tooltip("교체할 프리팹 (비우면 Assets/Buildings/<category>*.prefab 자동 검색)")]
        public GameObject prefab;
        [Tooltip("현재 들어 있는 모델 (자리표시 박스 또는 프리팹 인스턴스)")]
        public GameObject current;

        void OnDrawGizmosSelected()
        {
            Gizmos.color = new Color(0.3f, 1f, 0.3f, 0.8f);
            Gizmos.DrawWireCube(transform.position + Vector3.up * height * 0.5f, new Vector3(footprint.x, height, footprint.y));
        }
    }
}
