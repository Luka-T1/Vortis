import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.hud_state import HudState
from gui import web_hud


def fake_bridge(state):
    sent = []
    snaps = []
    real = state.snapshot
    state.snapshot = lambda: (snaps.append(1), real())[1]
    b = SimpleNamespace(loaded=True, state=SimpleNamespace(emit=sent.append))
    return b, sent, snaps


def test_unchanged_state_neither_serializes_nor_emits(monkeypatch):
    st = HudState()
    monkeypatch.setattr(web_hud, "STATE", st)
    b, sent, snaps = fake_bridge(st)
    b._seen = st.version()
    for _ in range(20):
        web_hud.Bridge.push(b)
    assert sent == [] and snaps == []


def test_change_is_pushed_once(monkeypatch):
    st = HudState()
    monkeypatch.setattr(web_hud, "STATE", st)
    b, sent, snaps = fake_bridge(st)
    b._seen = st.version()
    st.update(status="LISTENING")
    web_hud.Bridge.push(b)
    web_hud.Bridge.push(b)
    assert len(sent) == 1


def test_idle_throttle_present_in_page():
    page = web_hud.PAGE.read_text(encoding="utf-8")
    assert "function restful()" in page
    assert "setTimeout(()=>{restT=0;kick(0);},restSoft?SOFT_MS:1000)" in page
    assert "function kick(hold)" in page and "kick(1500)" in page
    assert "if(restful()&&now-prev<100)" not in page
