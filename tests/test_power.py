import pytest

from core import power
from core.power import (LISTENING, MUTED, RESTARTING, SHUTTING_DOWN, SLEEPING, PowerState,
                        next_state)


@pytest.mark.parametrize("state,event,source,after", [
    (SLEEPING, power.WAKE, power.WAKE_WORD, LISTENING),
    (SLEEPING, power.WAKE, "hotkey", LISTENING),
    (LISTENING, power.SLEEP, power.VOICE, SLEEPING),
    (LISTENING, power.MUTE, power.VOICE, MUTED),
    (MUTED, power.UNMUTE, "hotkey", LISTENING),
    (MUTED, power.UNMUTE, "button", LISTENING),
    (MUTED, power.WAKE, "tray", LISTENING),
    (LISTENING, power.SHUTDOWN, power.VOICE, SHUTTING_DOWN),
    (LISTENING, power.RESTART, power.VOICE, RESTARTING),
    (SLEEPING, power.SHUTDOWN, "tray", SHUTTING_DOWN),
])
def test_transitions(state, event, source, after):
    assert next_state(state, event, source) == after


@pytest.mark.parametrize("event", [power.UNMUTE, power.WAKE, power.SLEEP, power.SHUTDOWN, power.RESTART])
def test_muted_ignores_everything_it_hears(event):
    assert next_state(MUTED, event, power.VOICE) == MUTED
    assert next_state(MUTED, event, power.WAKE_WORD) == MUTED


@pytest.mark.parametrize("event", [power.SLEEP, power.MUTE, power.SHUTDOWN, power.RESTART, power.UNMUTE])
def test_sleeping_only_answers_the_wake_word(event):
    assert next_state(SLEEPING, event, power.VOICE) == SLEEPING


def test_wake_word_while_awake_does_nothing():
    assert next_state(LISTENING, power.WAKE, power.WAKE_WORD) == LISTENING


@pytest.mark.parametrize("final", [SHUTTING_DOWN, RESTARTING])
@pytest.mark.parametrize("event", power.EVENTS)
def test_final_states_are_final(final, event):
    assert next_state(final, event, "hotkey") == final


def test_unknown_event_keeps_state():
    assert next_state(LISTENING, "dance", power.VOICE) == LISTENING


def test_mute_then_manual_unmute_never_deadlocks():
    p = PowerState(LISTENING)
    p.send(power.MUTE, power.VOICE)
    assert p.muted and not p.accepts_audio() and not p.feeds_wake_word()
    for source in (power.VOICE, power.WAKE_WORD):
        p.send(power.UNMUTE, source)
        assert p.muted
    p.send(power.UNMUTE, "hotkey")
    assert p.awake and p.accepts_audio()


def test_listeners_see_only_real_changes():
    p = PowerState(SLEEPING)
    seen = []
    p.subscribe(seen.append)
    p.send(power.SLEEP, power.VOICE)
    p.send(power.WAKE, power.WAKE_WORD)
    p.send(power.WAKE, power.WAKE_WORD)
    assert [(c.before, c.after) for c in seen] == [(SLEEPING, LISTENING)]


def test_listener_error_does_not_break_transition():
    p = PowerState(LISTENING)
    p.subscribe(lambda c: 1 / 0)
    assert p.send(power.SLEEP, power.VOICE).after == SLEEPING
    assert p.asleep


def test_full_cycle():
    p = PowerState(SLEEPING)
    steps = [(power.WAKE, power.WAKE_WORD, LISTENING), (power.MUTE, power.VOICE, MUTED),
             (power.UNMUTE, "hotkey", LISTENING), (power.SLEEP, power.VOICE, SLEEPING),
             (power.WAKE, power.WAKE_WORD, LISTENING), (power.SHUTDOWN, power.VOICE, SHUTTING_DOWN)]
    for event, source, want in steps:
        assert p.send(event, source).after == want
    assert p.send(power.WAKE, "hotkey").after == SHUTTING_DOWN


def test_force_respects_final_state():
    p = PowerState(LISTENING)
    p.force(MUTED)
    assert p.muted
    p.send(power.SHUTDOWN, "tray")
    p.force(LISTENING)
    assert p.state == SHUTTING_DOWN
