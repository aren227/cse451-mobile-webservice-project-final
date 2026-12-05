from eval.common import collapse, edit_distance, iou, load_vocab, norm_edit_distance, similarity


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


def test_similarity_matches_vocab():
    v = load_vocab()
    assert similarity(v, "top_color", "navy", "blue") == 0.6
    assert similarity(v, "top_color", "blue", "navy") == 0.6
    assert similarity(v, "bottom_type", "pants", "jeans") == 0.5
    assert similarity(v, "top_color", "gray", "unknown") == v["similarity"]["unknown_score"]
    assert similarity(v, "top_color", "red", "green") == 0.0
