import pytest

from core import killphrase, power
from core.voicecmd import parse


@pytest.mark.parametrize("text,event", [
    ("Jarvis, mute.", power.MUTE),
    ("Jarvis mute", power.MUTE),
    ("Jarvis, stop listening.", power.MUTE),
    ("Hey Jarvis, mute yourself", power.MUTE),
    ("Jarvise, utišaj se", power.MUTE),
    ("Jarvis, unmute.", power.UNMUTE),
    ("Jarvis, start listening.", power.UNMUTE),
    ("Jarvis, go to sleep.", power.SLEEP),
    ("Jarvis sleep", power.SLEEP),
    ("Jarvise, idi na spavanje", power.SLEEP),
    ("Jarvis, restart.", power.RESTART),
    ("Jarvis, restart yourself please", power.RESTART),
    ("Jarvise, restartuj se", power.RESTART),
])
def test_commands(text, event):
    assert parse(text) == event


@pytest.mark.parametrize("text", [
    "", "mute", "stop listening", "go to sleep", "restart", "restart the computer",
    "I need to restart my router", "Jarvis, restart the computer", "the mute button is broken",
    "I told him to stop listening to that song", "Jarvis what do you think about sleep",
    "my kids never go to sleep", "Travis, mute", "Jarvis is going to sleep now I think so",
    "Jarvis, mute the TV in the living room please",
])
def test_unrelated_speech_is_not_a_command(text):
    assert parse(text) is None


@pytest.mark.parametrize("text", ["Jarvis, mute.", "Jarvis, go to sleep.", "Jarvis, restart."])
def test_commands_never_read_as_shutdown(text):
    assert not killphrase.is_kill(text)


@pytest.mark.parametrize("text", ["Jarvis, shut down.", "Shut down.", "Ugasi se"])
def test_shutdown_phrases_stay_with_killphrase(text):
    assert killphrase.is_kill(text)
    assert parse(text) is None
