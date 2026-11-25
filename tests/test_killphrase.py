import pytest

from core.killphrase import is_kill


@pytest.mark.parametrize("text", [
    "shut down", "Jarvis, shut down", "please turn off", "Shut yourself down now",
    "isključi se", "Jarvis ugasi se", "ugasi se odmah", "izgasi se", "Јарвис, угаси се",
    "stop and shut down", "turn yourself off.",
])
def test_kill_phrases(text):
    assert is_kill(text)


@pytest.mark.parametrize("text", [
    "how do I shut down windows", "turn off the lights in the living room",
    "isključi televizor", "ugasi svetlo", "what does quit mean in vim and how do I use it",
    "", "good morning", "shut the door",
])
def test_normal_sentences_are_not_kill(text):
    assert not is_kill(text)
