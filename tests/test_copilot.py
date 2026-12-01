from core.copilot import Copilot, analyze, nice


def profile(**kw):
    base = {"size_mm": [60, 40, 20], "features": ["Extrusion1"], "volume_cm3": 48.0, "cuts": 0}
    base.update(kw)
    return base


def ids(p):
    return [s.id for s in analyze(p)]


def test_sharp_box_gets_fillet_and_shell():
    found = ids(profile())
    assert "fillet-1" in found or any(i.startswith("fillet") for i in found)
    assert any(i.startswith("shell") for i in found)


def test_fillet_not_repeated_once_applied():
    found = ids(profile(features=["Extrusion1", "Fillet1"]))
    assert not any(i.startswith("fillet") for i in found)


def test_thin_part_is_top_priority_and_advice_only():
    top = analyze(profile(size_mm=[60, 40, 1], volume_cm3=2.4))[0]
    assert top.id == "thin" and not top.steps


def test_nonstandard_size_offers_snap_with_resize_step():
    found = analyze(profile(size_mm=[59.3, 40, 20]))
    snap = [s for s in found if s.id.startswith("snap-x")][0]
    assert snap.steps == [("resize", {"axis": "x", "value": 60.0})]


def test_slender_only_for_bars_not_plates():
    assert "slender" not in ids(profile(size_mm=[140, 90, 12], volume_cm3=151, cuts=1))
    assert "slender" in ids(profile(size_mm=[140, 12, 10], volume_cm3=16, cuts=1))


def test_nice_picks_stock_sizes():
    assert nice(59.3) == 60 and nice(7.2) == 7 and nice(123) == 125


def test_dismissed_do_not_return_and_speaker_called_once():
    c = Copilot()
    said = []
    c.speaker = said.append
    c.update(profile())
    c.update(profile())
    assert len(said) == 1
    first = c.top()[0]
    assert c.dismiss(first.id)
    assert first.id not in [s.id for s in c.update(profile())]


def test_empty_profile_is_quiet():
    assert analyze({}) == []
