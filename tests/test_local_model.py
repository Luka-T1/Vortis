import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import models
from providers.llm_openai import OpenAICompatLLM

LOCAL = "http://127.0.0.1:11434/v1"


def body(base, model):
    return OpenAICompatLLM({"base_url": base, "model": model})._body([], None, False, None)


def test_local_qwen_answers_without_thinking():
    assert body(LOCAL, "qwen3.5:4b")["reasoning_effort"] == "none"


@pytest.mark.parametrize("base, model", [(LOCAL, "llama3.2"), ("https://api.example.com/v1", "qwen3.5:4b")])
def test_other_models_are_left_alone(base, model):
    assert "reasoning_effort" not in body(base, model)


@pytest.mark.parametrize("asked, want", [("llama3.2", "qwen3.5:4b"), ("qwen3:8b", "qwen3:8b")])
def test_missing_local_model_falls_back_to_the_fast_one(monkeypatch, asked, want):
    monkeypatch.setattr(models, "ollama_installed", lambda base: ["qwen3:8b", "qwen3:4b", "qwen3.5:4b"])
    assert models.ollama_config({"ollama": {"base_url": LOCAL, "model": asked}})["model"] == want
