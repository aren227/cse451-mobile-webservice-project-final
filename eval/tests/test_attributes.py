from eval.attributes import attribute_metrics
from eval.match_gt import match_all
from eval.tests.conftest import ATTRS, sighting


def test_attribute_counts_and_confusion(small_ds):
    good = dict(ATTRS["P01"])
    bad = dict(ATTRS["P01"], top_color="navy", gender="unknown", carry="sword")  # 오답 / unknown / 어휘 밖
    ss = [sighting(1, "cam01", 5, [100, 100, 140, 200], good),
          sighting(2, "cam01", 6, [100, 100, 140, 200], bad),
          sighting(3, "cam01", 50, [500, 10, 540, 100], good)]  # 비매칭 → 제외
    a = attribute_metrics(small_ds, ss, match_all(ss, small_ds))
    assert a["num_sightings_evaluated"] == 2
    tc = a["fields"]["top_color"]
    assert (tc["correct"], tc["wrong"], tc["unknown"]) == (1, 1, 0) and tc["accuracy"] == 0.5
    g = a["fields"]["gender"]
    assert (g["correct"], g["unknown"], g["accuracy"], g["accuracy_all"]) == (1, 1, 1.0, 0.5)
    c = a["fields"]["carry"]
    assert c["invalid"] == 1 and c["accuracy"] == 0.5
    # soft: gray→navy 유사도 0 / gender unknown 0.3
    assert tc["soft"] == 0.5 and g["soft"] == 0.65
    cf = a["confusion"]["top_color"]
    gi, pi = cf["labels_gt"].index("gray"), cf["labels_pred"].index("navy")
    assert cf["matrix"][gi][pi] == 1 and cf["matrix"][gi][gi] == 1
    gu = a["confusion"]["gender"]
    assert gu["matrix"][gu["labels_gt"].index("male")][gu["labels_pred"].index("unknown")] == 1


def test_gt_null_field_skipped(small_ds):
    # P03 의 carry 는 GT null → 평가에서 빠짐 (P03 은 GT 에 없으므로 직접 match 를 만든다)
    ss = [sighting(1, "cam01", 5, [100, 100, 140, 200], dict(ATTRS["P03"], carry="cane"))]
    ms = [{"id": 1, "pid": "P03", "cam": "cam01", "frame": 5}]
    a = attribute_metrics(small_ds, ss, ms)
    assert a["fields"]["carry"]["n"] == 0 and a["fields"]["carry"]["gt_missing"] == 1
    assert a["fields"]["top_color"]["accuracy"] == 1.0
