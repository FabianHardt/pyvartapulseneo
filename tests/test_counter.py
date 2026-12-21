from pyvartapulseneo import CounterGuard
from pyvartapulseneo.counter import CONFIRM_READINGS


def test_accepts_plausible_increase():
    guard = CounterGuard()
    assert guard.update(1000, 0) == 1000
    assert guard.update(1010, 10) == 1010


def test_ignores_drop_to_zero():
    guard = CounterGuard()
    guard.update(2_097_018, 0)
    assert guard.update(0, 10) == 2_097_018
    assert guard.update(2_097_020, 20) == 2_097_020


def test_ignores_jump():
    guard = CounterGuard()
    guard.update(1000, 0)
    # 10 kWh in 10 s would need 3.6 MW
    assert guard.update(11_000, 10) == 1000


def test_accepts_new_baseline_after_confirmation():
    guard = CounterGuard()
    guard.update(2_097_018, 0)
    for i in range(CONFIRM_READINGS - 1):
        assert guard.update(5 + i, 10 * (i + 1)) == 2_097_018
    last = 5 + CONFIRM_READINGS - 1
    assert guard.update(last, 10 * CONFIRM_READINGS) == last


def test_implausible_pending_restarts_confirmation():
    guard = CounterGuard()
    guard.update(2_097_018, 0)
    guard.update(5, 10)
    guard.update(50_000, 20)
    for i in range(CONFIRM_READINGS - 2):
        assert guard.update(50_000 + i, 30 + 10 * i) == 2_097_018


def test_none_keeps_last_value():
    guard = CounterGuard()
    assert guard.update(None, 0) is None
    guard.update(5, 1)
    assert guard.update(None, 2) == 5
