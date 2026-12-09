from core import occlusion


def test_no_window_is_never_covered():
    assert occlusion.covered(0) is False


def test_other_platforms_report_visible(monkeypatch):
    monkeypatch.setattr(occlusion.sys, "platform", "linux")
    assert occlusion.covered(12345) is False

