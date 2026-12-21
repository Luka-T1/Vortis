import pytest

from core import models
from core.basics import local
from core.strong_work import is_strong


@pytest.fixture
def seen(monkeypatch):
    cfg = {"order": ["gemini", "ollama"], "claude": "hard"}
    monkeypatch.setattr(models, "settings", lambda: cfg)
    monkeypatch.setattr(models, "configured", lambda r, cfg=None, probe=True: True)
    monkeypatch.setattr(models, "cooling", lambda r: False)
    rungs = []

    def ask(self, rung, *a, **k):
        rungs.append(rung)
        raise RuntimeError("down")

    monkeypatch.setattr(models.Cascade, "_ask", ask)
    monkeypatch.setattr(models, "cool", lambda *a: None)
    return rungs


def run(prompt, **kw):
    with pytest.raises(models.NoModel):
        models.Cascade(log=lambda m: None).turn("", [{"role": "user", "text": prompt}], **kw)


@pytest.mark.parametrize("prompt", ["popravi bug u main.py", "napiši mi mejl profesoru", "Ispravi grešku", "fix this function",
                                    "objasni ovaj kod"])
def test_code_and_writing_go_to_claude_only(seen, prompt):
    run(prompt, level=models.EASY, cheap_only=True)
    assert seen == ["claude"]


@pytest.mark.parametrize("kw", [{"level": models.NORMAL}, {"level": models.HARD}])
def test_local_model_does_no_real_work(seen, kw):
    run("sredi mi raspored za nedelju", cheap_only=True, **kw)
    assert "ollama" not in seen


def test_local_model_may_still_give_a_short_answer(seen):
    run("koji je glavni grad Perua", level=models.EASY, cheap_only=True)
    assert seen == ["gemini", "ollama"]


def test_ordinary_words_are_not_code():
    assert not is_strong("kakvo je vreme kod kuće")
    assert not is_strong("otvori program za muziku")
    assert not local.suits("objasni mi ovaj kod")
