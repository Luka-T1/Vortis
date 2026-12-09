def test_claude_is_dropped_from_the_ladder_once_the_daily_budget_is_spent(monkeypatch):
    from core import models, usage

    monkeypatch.setattr(models, "settings", lambda: {**models.DEFAULTS, "order": ["gemini"], "claude": "hard"})
    monkeypatch.setattr(usage, "daily_cap", lambda: 1000)
    assert "claude" in models.ladder(models.HARD)
    usage.record("think", "sonnet", {"input_tokens": 900, "output_tokens": 200})
    assert usage.over_budget()
    assert "claude" not in models.ladder(models.HARD)


def test_extra_provider_needs_a_key(monkeypatch):
    from core import models

    cfg = {**models.DEFAULTS}
    monkeypatch.setattr(models, "secret", lambda name: "")
    assert not models.configured("groq", cfg)
    monkeypatch.setattr(models, "secret", lambda name: "k" if name == "GROQ_API_KEY" else "")
    assert models.configured("groq", cfg)
    assert models.model_of("groq", models.NORMAL, cfg) == "llama-3.3-70b-versatile"


def test_ollama_falls_back_to_an_installed_model(monkeypatch):
    from core import models

    monkeypatch.setattr(models, "ollama_installed", lambda base: ["qwen3.5:2b"])
    cfg = {**models.DEFAULTS, "ollama": {"base_url": "http://127.0.0.1:11434/v1", "model": "llama3.2"}}
    assert models.ollama_config(cfg)["model"] == "qwen3.5:2b"
    cfg["ollama"]["model"] = "qwen3.5"
    monkeypatch.setattr(models, "ollama_installed", lambda base: ["qwen3.5:latest"])
    assert models.ollama_config(cfg)["model"] == "qwen3.5"
