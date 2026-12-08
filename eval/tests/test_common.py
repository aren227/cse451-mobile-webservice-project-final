from eval.common import collapse, edit_distance, iou, load_vocab, merge_values, norm_edit_distance
from eval.mock_api import attr_score


def test_iou():
    assert iou([0, 0, 10, 10], [0, 0, 10, 10]) == 1.0
    assert iou([0, 0, 10, 10], [10, 10, 20, 20]) == 0.0
    assert abs(iou([0, 0, 10, 10], [5, 0, 15, 10]) - 50 / 150) < 1e-9


def test_edit_distance():
    assert edit_distance([], []) == 0
    assert edit_distance(["a", "b", "c"], ["a", "b", "c"]) == 0
    assert edit_distance(["a", "b", "c"], ["a", "c"]) == 1
    assert edit_distance(["cam01", "cam02"], ["cam02", "cam01"]) == 2
    assert edit_distance("kitten", "sitting") == 3


def test_norm_edit_distance_and_collapse():
    assert collapse(["c1", "c1", "c2", "c2", "c1"]) == ["c1", "c2", "c1"]
    assert norm_edit_distance([], []) == 0.0
    assert norm_edit_distance(["c1", "c2", "c3", "c4"], ["c1", "c3", "c4"]) == 0.25
    assert norm_edit_distance(["c1"], []) == 1.0


def test_merge_values():
    v = load_vocab()
    assert "navy" not in v["colors"] and "brown" not in v["colors"] and "jeans" not in v["fields"]["bottom_type"]["values"]
    a = {"top_color": "navy", "bottom_color": "brown", "gender": "male", "hat": "navy", "bottom_type": "jeans"}
    assert merge_values(a, v) == {"top_color": "black", "bottom_color": "black", "gender": "male", "hat": "navy",
                                  "bottom_type": "pants"}
    assert a["top_color"] == "navy" and a["bottom_type"] == "jeans"   # 사본을 돌려줌
    assert merge_values({}, v) == {} and merge_values(None, v) is None


def test_attr_score_counts_exact_matches():
    v = load_vocab()
    q = {"gender": "male", "top_color": "black", "bottom_color": "blue", "hat": None, "bag": "unknown"}
    assert attr_score(q, {"gender": "male", "top_color": "black", "bottom_color": "blue"}, v) == 1.0
    # 지정 3개 중 gender 만 같음 (unknown·다른 색은 0점, 부분 점수 없음)
    assert attr_score(q, {"gender": "male", "top_color": "unknown", "bottom_color": "gray"}, v) == 1 / 3
    assert attr_score({}, {"gender": "male"}, v) == 0.0
