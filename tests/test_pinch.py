"""core/pinch.py on clean hands: what each rule does on its own."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import pinch
from pinch_sim import still


def run(frames, fps=30, cfg=None, start=0.0, side="Right", label="None", score=0.0):
    m = pinch.PinchMachine(cfg)
    out, t = [], start
    for lm in frames:
        out.append(m.lost(t) if lm is None else m.update(lm, label, score, t, side))
        t += 1.0 / fps
    return out, m


def events(out):
    return [o.event for o in out if o.event not in ("none", "hold")]


OPEN, TOUCH = still(0.0), still(1.0)


def test_a_pinch_presses_once_and_its_release_is_the_only_release():
    out, _ = run([OPEN] * 5 + [TOUCH] * 12 + [OPEN] * 6)
    assert events(out) == ["press", "release"]
    assert not out[-1].down


@pytest.mark.parametrize("fps", [10, 15, 30])
def test_same_decision_at_any_frame_rate(fps):
    n = lambda s: max(1, round(s * fps))
    out, _ = run([OPEN] * n(0.5) + [TOUCH] * n(0.6) + [OPEN] * n(0.5), fps)
    assert events(out) == ["press", "release"]


def test_one_noisy_frame_neither_presses_nor_releases():
    out, _ = run([OPEN] * 6 + [TOUCH] + [OPEN] * 6)
    assert events(out) == []
    out, _ = run([OPEN] * 5 + [TOUCH] * 10 + [OPEN] + [TOUCH] * 5 + [OPEN] * 6)
    assert events(out) == ["press", "release"]


def test_a_hand_that_appears_pinched_does_not_press():
    out, _ = run([TOUCH] * 20)
    assert events(out) == []


def test_fist_with_the_thumb_on_the_index_is_not_a_pinch():
    fist = still(0.0, f=1.0)
    out, _ = run([OPEN] * 5 + [fist] * 30, label="Closed_Fist", score=0.9)
    assert events(out) == []
    out, _ = run([OPEN] * 5 + [fist] * 30)
    assert events(out) == []


def test_a_fist_formed_during_a_pinch_cancels_it():
    out, _ = run([OPEN] * 5 + [TOUCH] * 10 + [still(1.0, f=0.5)] * 2 + [still(1.0, f=1.0)] * 10 + [OPEN] * 8)
    assert events(out) == ["press", "cancel"]
    assert [o.reason for o in out if o.event == "cancel"] == ["fist"]


def test_a_short_dropout_is_tolerated_and_a_long_one_cancels_never_releases():
    out, _ = run([OPEN] * 5 + [TOUCH] * 8 + [None] * 3 + [TOUCH] * 4 + [OPEN] * 6)
    assert events(out) == ["press", "release"]
    out, _ = run([OPEN] * 5 + [TOUCH] * 8 + [None] * 12 + [OPEN] * 6)
    assert events(out) == ["press", "cancel"]
    assert "release" not in events(out)


def test_a_pinched_hand_coming_back_after_a_long_loss_does_not_press_again():
    out, _ = run([OPEN] * 5 + [TOUCH] * 8 + [None] * 12 + [TOUCH] * 12)
    assert events(out) == ["press", "cancel"]


def test_a_teleport_or_another_hand_cancels():
    far = still(1.0, cx=0.9, cy=0.2)
    out, _ = run([OPEN] * 5 + [TOUCH] * 8 + [far] * 6 + [OPEN] * 6)
    assert events(out) == ["press", "cancel"]
    m = pinch.PinchMachine()
    t = 0.0
    for lm, side in [(OPEN, "Right")] * 5 + [(TOUCH, "Right")] * 8 + [(TOUCH, "Left")] * 4:
        m.update(lm, "None", 0.0, t, side)
        t += 1 / 30
    assert not m.down


def test_a_second_hand_cancels_the_pinch():
    m = pinch.PinchMachine()
    t = 0.0
    for lm in [OPEN] * 5 + [TOUCH] * 8:
        m.update(lm, "None", 0.0, t)
        t += 1 / 30
    o = m.update(TOUCH, "None", 0.0, t, "Right", hands=2)
    assert o.event == "cancel" and o.reason == "hands"


def test_a_contact_shorter_than_the_minimum_is_cancelled():
    cfg = pinch.PinchConfig(min_pinch_ms=400)
    out, _ = run([OPEN] * 5 + [TOUCH] * 4 + [OPEN] * 6, cfg=cfg)
    assert events(out) == ["press", "cancel"]
    assert [o.reason for o in out if o.event == "cancel"] == ["short"]


def test_release_is_where_the_pointer_was_before_the_fingers_opened():
    seq = [still(1.0, cx=0.40)] * 8
    opening = [still(0.6, cx=0.40), still(0.2, cx=0.40), still(0.0, cx=0.43), still(0.0, cx=0.46), still(0.0, cx=0.5)]
    out, _ = run([still(0.0, cx=0.40)] * 5 + seq + opening + [still(0.0, cx=0.5)] * 3)
    rel = next(o for o in out if o.event == "release")
    held = next(o for o in out if o.event == "hold")
    assert abs(rel.x - held.x) < 0.02
    after = still(0.0, cx=0.5)
    ux_open = pinch.PinchMachine(project=lambda x, y: (x, y))
    assert abs(rel.x - (pinch.features(after).mid[0])) > 0.03


def test_two_pinches_in_a_row_need_the_fingers_to_open_between_them():
    out, _ = run([OPEN] * 5 + [TOUCH] * 8 + [OPEN] * 5 + [TOUCH] * 8 + [OPEN] * 5)
    assert events(out) == ["press", "release", "press", "release"]


def test_config_defaults_are_a_consistent_set_and_the_file_matches_them():
    cfg = pinch.load_config()
    assert cfg == pinch.PinchConfig()
    assert cfg.close_ratio < cfg.guard_ratio < cfg.open_ratio


def test_config_survives_a_missing_broken_or_absurd_file(tmp_path):
    assert pinch.load_config(tmp_path / "none.yaml") == pinch.PinchConfig()
    bad = tmp_path / "bad.yaml"
    bad.write_text("close_ratio: [1, 2\n", encoding="utf-8")
    assert pinch.load_config(bad) == pinch.PinchConfig()
    bad.write_text("close_ratio: 0.9\nopen_ratio: 0.3\n", encoding="utf-8")
    assert pinch.load_config(bad) == pinch.PinchConfig()
    bad.write_text("close_ratio: abc\nmin_pinch_ms: 150\n", encoding="utf-8")
    cfg = pinch.load_config(bad)
    assert cfg.close_ratio == pinch.PinchConfig().close_ratio and cfg.min_pinch_ms == 150


def test_every_config_value_has_a_written_reason():
    text = (Path(__file__).resolve().parents[1] / "config" / "pinch.yaml").read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(text):
        if line and not line.startswith("#") and ":" in line:
            j = i - 1
            while j >= 0 and text[j].startswith("#") is False and text[j].strip() and ":" in text[j]:
                j -= 1
            assert j >= 0 and text[j].startswith("#"), f"no reason above {line}"
