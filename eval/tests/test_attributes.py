import json

from eval.attributes import attribute_metrics
from eval.dataset import Dataset
from eval.match_gt import match_all
from eval.tests.conftest import ATTRS, sighting


def test_attribute_counts_and_confusion(small_ds):
    good = dict(ATTRS["P01"])
    bad = dict(ATTRS["P01"], top_color="blue", gender="unknown", carry="sword")  # 오답 / unknown / 어휘 밖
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
    assert "soft" not in tc                         # 부분 점수 없음
    cf = a["confusion"]["top_color"]
    assert "navy" not in cf["labels_gt"] and "brown" not in cf["labels_pred"]
    gi, pi = cf["labels_gt"].index("gray"), cf["labels_pred"].index("blue")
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


def test_gt_merged_colors_converted_at_load(small_ds):
    # Unity GT 는 아직 navy·brown 을 씀 → Dataset 을 읽을 때 black 으로 (속성 정확도·검색어 모두 같은 어휘)
    mp = small_ds.root / "manifest.json"
    m = json.loads(mp.read_text())
    m["persons"][0]["attributes"].update(top_color="navy", bottom_color="brown", bottom_type="jeans")
    mp.write_text(json.dumps(m))
    ds = Dataset(small_ds.root)
    assert ds.attrs("P01")["top_color"] == "black" and ds.attrs("P01")["bottom_color"] == "black"
    assert ds.attrs("P01")["bottom_type"] == "pants"
    assert ds.attrs("P02")["top_color"] == "pink"
