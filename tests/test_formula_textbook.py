"""Handling formulas against a worked textbook problem.

Problem: steady cornering of a car with 1901 lb front, 1552 lb rear and a 100.6 in wheelbase (Gillespie, Fundamentals of
Vehicle Dynamics, steady-state cornering chapter). The book itself was not at hand. The data and the printed answers are
taken from a public solution: skill-lync.com, "Problem Set-1b Week 11 Challenge: Basic Handling parameters". The expected
values below are worked out here by hand from that data; the printed answers are compared where they are printed.
"""
import math
from types import SimpleNamespace

import numpy as np
import pytest

from core.formula.vehicle import Bicycle, Car, G

LB, INCH, FT, MPH = 4.4482216, 0.0254, 0.3048, 0.44704
WF, WR, L = 1901 * LB, 1552 * LB, 100.6 * INCH
CF_TIRE, CR_TIRE = 232.11, 195.24
V = 60 * MPH


@pytest.fixture
def car():
    m = (WF + WR) / G
    cf, cr = (2 * c * LB * math.degrees(1) for c in (CF_TIRE, CR_TIRE))
    b = WF / (WF + WR) * L
    return Bicycle(m, 2500.0, L - b, b, cf, cr, V)


def understeer(car):
    """The program's own gradient in deg/g, fed with the book's car."""
    stub = SimpleNamespace(m=car.m, L=L, a=car.a, b=car.b, axle_stiffness=lambda: (car.cf, car.cr))
    return Car.bicycle_gradient(stub)


def test_understeer_gradient(car):
    by_hand = 950.5 / 232.11 - 776 / 195.24
    assert understeer(car) == pytest.approx(by_hand, abs=1e-6)
    assert understeer(car) == pytest.approx(0.120, abs=0.0005)


def test_yaw_gain_at_60_mph(car):
    characteristic = math.sqrt(57.29578 * L * G / 0.1204)
    assert car.yaw_gain() == pytest.approx(V / L / (1 + (V / characteristic) ** 2), rel=1e-3)
    assert car.yaw_gain() == pytest.approx(9.96, rel=0.01)


def test_lateral_acceleration_gain_at_60_mph(car):
    per_degree = car.yaw_gain() * V / G / math.degrees(1)
    assert per_degree == pytest.approx(0.475, rel=0.01)


def test_sideslip_on_an_800_ft_turn_at_60_mph(car):
    beta, yaw = np.linalg.solve(-car.A, car.B)
    slip = math.degrees(beta / yaw * V / (800 * FT))
    by_hand = math.degrees(car.b / (800 * FT)) - 776 / 195.24 * V ** 2 / (800 * FT) / G
    assert slip == pytest.approx(by_hand, abs=1e-6)
    assert slip == pytest.approx(-0.86, abs=0.01)


def test_low_speed_steer_is_the_wheelbase_over_the_radius():
    """By hand 57.3 L/R; the public solution prints 0.96 for 500 ft, and for 50 ft a value cut to 0.167 rad first."""
    m = (WF + WR) / G
    for feet, by_hand in ((500, 0.96066), (200, 2.40165), (50, 9.60661)):
        slow = Bicycle(m, 2500.0, L * 0.45, L * 0.55, 1e5, 1e5, 0.05)
        assert math.degrees(0.05 / (feet * FT) / slow.yaw_gain()) == pytest.approx(by_hand, abs=1e-4)
