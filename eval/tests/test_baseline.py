"""eval/baseline.py: 중간 코드 없이 기록·집계 로직만 확인 (torch 불필요)."""
import types

from eval.baseline import compare_with_gt, count_only, install_recorder, load_person_boxes


class FakeChangeDetection:
    """중간 코드 ChangeDetection.add 와 같은 규칙 (클래스별 0→1 이면 send)."""

    def __init__(self, names):
        self.result_prev = [0] * len(names)
        self.sent = 0

    def add(self, names, detected_current, save_dir, image):
        self.title, self.text, flag = "", "", 0
        for i, (a, b) in enumerate(zip(self.result_prev, detected_current)):
            if a == 0 and b == 1:
                flag, self.title = 1, names[i]
                self.text += names[i] + ", "
        self.result_prev = detected_current[:]
        if flag:
            self.send(save_dir, image)

    def send(self, save_dir, image):
        self.sent += 1


def _run(seq, names=("person", "car")):
    mod = types.SimpleNamespace(ChangeDetection=type("CD", (FakeChangeDetection,), {}))
    rec = install_recorder(mod)
    cd = mod.ChangeDetection(names)
    for det in seq:
        cd.add(list(names), list(det), None, None)
    return rec, cd


def test_recorder_keeps_original_logic_and_frame_numbers():
    rec, cd = _run([(0, 0), (1, 0), (1, 0), (0, 0), (1, 1), (1, 1), (1, 0), (0, 1)])
    assert cd.sent == 3                                        # 원래 send 도 불림
    assert [p["frame"] for p in rec["posts"]] == [1, 4, 7]
    assert rec["posts"][1]["classes"] == ["person", "car"]
    assert rec["person"] == [0, 1, 1, 0, 1, 1, 1, 0]


def test_count_only():
    rec, _ = _run([(0, 0), (1, 0), (0, 0), (1, 0), (0, 1)] * 3)
    c = count_only(rec, fps=15)
    assert c["frames"] == 15 and c["posts"] == 9 and c["posts_with_person"] == 6
    assert c["posts_by_class"] == {"person": 6, "car": 3}
    assert c["posts_per_minute"] == round(9 / (15 / 15 / 60), 2) and c["attr_fields_in_post"] == 0


def test_load_person_boxes(tmp_path):
    (tmp_path / "cam01_3.txt").write_text("0 0.5 0.5 0.2 0.4\n2 0.1 0.1 0.1 0.1\n")   # frame 3 (1부터) → 2
    boxes = load_person_boxes(tmp_path, "cam01", 100, 50)
    assert list(boxes) == [2] and [round(v, 6) for v in boxes[2][0]] == [40.0, 15.0, 60.0, 35.0]


def test_compare_with_gt(small_ds):
    # small_ds cam01: P01 0~20 [100,100,140,200], P02 10~30 [300,100,340,200] / cam02 P01 은 여기서 안 봄
    seq = [(1, 0)] * 31 + [(0, 0)] * 9   # 0~30 계속 person → 게시는 프레임 0 한 번
    rec, _ = _run(seq)
    rec["posts"] += [{"frame": 15, "classes": ["car"]}, {"frame": 35, "classes": ["car"]}]   # 다른 클래스 게시
    boxes = {0: [[101, 100, 140, 201]], 15: [[100, 100, 140, 200]], 35: []}
    r = compare_with_gt(small_ds, "cam01", rec, boxes)
    assert r["persons_in_camera"] == 2 and r["persons_captured"] == 1 and r["persons_missed"] == ["P02"]
    assert [x["kind"] for x in r["posts_detail"]] == ["new", "duplicate", "empty"]
    assert r["appearances_started_while_person_present"] == 1   # P02 는 프레임 10 시작, 9 에 이미 person
    assert r["posts_until_target"] == 1
