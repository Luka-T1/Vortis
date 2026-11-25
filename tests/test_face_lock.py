import numpy as np

from core import face_lock


def test_classify_owner_stranger_none():
    owner = [np.array([1.0, 0.0, 0.0])]
    assert face_lock.classify([], owner) == "none"
    assert face_lock.classify([np.array([0.9, 0.1, 0.0])], owner) == "owner"
    assert face_lock.classify([np.array([0.0, 1.0, 0.0])], owner) == "stranger"
    assert face_lock.classify([np.array([0.0, 1.0, 0.0]), np.array([1.0, 0.05, 0.0])], owner) == "owner"


def test_decider_locks_after_away_time():
    d = face_lock.Decider(away=100, hits=2)
    d.reset(0)
    assert d.step("owner", 10) == ""
    assert d.step("none", 60) == ""
    assert d.step("none", 111) == "away"


def test_decider_needs_repeated_stranger():
    d = face_lock.Decider(away=1000, hits=2)
    d.reset(0)
    assert d.step("stranger", 1) == ""
    assert d.step("owner", 2) == ""
    assert d.step("stranger", 3) == ""
    assert d.step("stranger", 4) == "stranger"
