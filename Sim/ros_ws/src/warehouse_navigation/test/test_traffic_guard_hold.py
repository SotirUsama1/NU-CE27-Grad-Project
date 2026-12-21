#!/usr/bin/env python3
"""traffic_guard.py BlockClock: the other robot's short GOs between its STOPs do not restart the count before this
robot gets out of its way (H12 of 2026-12-21: husky1 stopped, crept 2 cm, stopped again, every ~2.5 s; mir1 never
moved). Run where rclpy is installed (the fleet container): python3 test_traffic_guard_hold.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))
from traffic_guard import AWAY_AFTER_S, BLOCK_GAP_S, BlockClock  # noqa: E402


def run(pattern, period=0.1):
    """feed (blocks, seconds) pieces every `period`; the largest held time seen"""
    clock, t, most = BlockClock(), 0.0, 0.0
    for blocks, seconds in pattern:
        for _ in range(round(seconds / period)):
            most = max(most, clock.update('husky1', blocks, t))
            t += period
    return most


def test_flicker_counts_as_one_long_stop():   # H12: STOP ~2.1 s, GO ~0.4 s, over and over
    assert run([(True, 2.1), (False, 0.4)] * 4) > AWAY_AFTER_S


def test_unbroken_stop():
    assert run([(True, AWAY_AFTER_S + 0.5)]) > AWAY_AFTER_S


def test_real_go_restarts_the_count():         # it drove on, then stopped again: a new count
    assert run([(True, 2.0), (False, BLOCK_GAP_S + 0.5), (True, 2.0)]) < AWAY_AFTER_S


def test_never_blocked():
    assert run([(False, 10.0)]) == 0.0


def test_robots_counted_apart():
    clock = BlockClock()
    clock.update('husky1', True, 0.0)
    assert clock.update('jackal1', False, 5.0) == 0.0
    assert clock.update('husky1', True, 5.0) == 5.0


if __name__ == '__main__':
    tests = [f for name, f in sorted(globals().items()) if name.startswith('test_')]
    for f in tests:
        f()
        print('ok', f.__name__)
    print(f'{len(tests)} passed')
