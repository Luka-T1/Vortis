from core import startup_listener as sl


def test_launcher_fires_once_within_cooldown(monkeypatch, tmp_path):
    started = []
    monkeypatch.setattr(sl, "app_running", lambda: False)
    monkeypatch.setattr(sl, "acknowledge", lambda: None)
    monkeypatch.setattr(sl, "launch_app", started.append)
    clock = [100.0]
    monkeypatch.setattr(sl.time, "monotonic", lambda: clock[0])
    la = sl.Launcher(tmp_path, cooldown=20)
    assert la.fire("wake word")
    clock[0] += 5
    assert not la.fire("wake word")
    clock[0] += 30
    assert la.fire("wake word")
    assert started == [tmp_path, tmp_path]


def test_launcher_never_starts_a_second_copy(monkeypatch, tmp_path):
    started = []
    monkeypatch.setattr(sl, "app_running", lambda: True)
    monkeypatch.setattr(sl, "launch_app", started.append)
    assert not sl.Launcher(tmp_path).fire("wake word")
    assert started == []


def test_run_prefers_the_wake_word(monkeypatch, tmp_path):
    from core import wake_word

    used = []
    monkeypatch.setattr(wake_word, "is_ready", lambda: True)
    monkeypatch.setattr(sl, "run_spotter", lambda root: used.append("spotter"))
    monkeypatch.setattr(sl, "run_whisper", lambda root: used.append("whisper"))
    sl.run(tmp_path)
    monkeypatch.setattr(wake_word, "is_ready", lambda: False)
    sl.run(tmp_path)
    assert used == ["spotter", "whisper"]
