"""Offline proof of the watchdog's restraint. Stdlib unittest, no network.

    python -m unittest discover -s watchdog

These tests exist because the dangerous failure of a supervisor is not
"it did not restart", it is "it restarted something it should not have".
Every test below asserts an ACTION THAT DID NOT HAPPEN.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import watchdog as wd  # noqa: E402


class FakeClock:
    def __init__(self, t: float = 0.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def build(verdict: str, clock: FakeClock, pid: int | None = None):
    """A watchdog with every effect faked. Returns (watchdog, restart_calls)."""
    calls: list[int] = []

    def restarter() -> bool:
        calls.append(1)
        return True

    dog = wd.Watchdog(
        prober=lambda: verdict,
        restarter=restarter,
        clock=clock,
        heartbeat=lambda state, restarts: None,
        disabled=lambda: False,
        pid_reader=lambda: pid,
    )
    return dog, calls


class RestraintTests(unittest.TestCase):
    def test_healthy_app_is_never_touched(self) -> None:
        clock = FakeClock(0.0)
        dog, calls = build(wd.PROBE_OK, clock)
        clock.t = 5000.0
        for _ in range(20):
            self.assertEqual(dog.tick(), "watching")
        self.assertEqual(calls, [])

    def test_a_single_failure_does_nothing(self) -> None:
        clock = FakeClock(0.0)
        dog, calls = build(wd.PROBE_DOWN, clock)
        clock.t = wd.BOOT_GRACE_S + 1  # past the boot grace
        self.assertEqual(dog.tick(), "failing")
        self.assertEqual(calls, [])

    def test_down_acts_only_after_the_debounce(self) -> None:
        clock = FakeClock(0.0)
        dog, calls = build(wd.PROBE_DOWN, clock)
        clock.t = wd.BOOT_GRACE_S + 1
        states = [dog.tick() for _ in range(wd.FAILURES_TO_ACT)]
        self.assertEqual(states[:-1], ["failing"] * (wd.FAILURES_TO_ACT - 1))
        self.assertEqual(states[-1], "restarted")
        self.assertEqual(len(calls), 1)

    def test_hung_needs_double_the_proof_of_down(self) -> None:
        clock = FakeClock(0.0)
        dog, calls = build(wd.PROBE_HUNG, clock)
        clock.t = wd.BOOT_GRACE_S + 1
        for _ in range(wd.HUNG_FAILURES_TO_ACT - 1):
            self.assertEqual(dog.tick(), "failing")
        self.assertEqual(calls, [], "a busy listener must not be killed early")
        self.assertEqual(dog.tick(), "restarted")

    def test_boot_grace_forgives_a_starting_app(self) -> None:
        clock = FakeClock(0.0)
        dog, calls = build(wd.PROBE_DOWN, clock)
        clock.t = wd.BOOT_GRACE_S - 1
        for _ in range(10):
            self.assertEqual(dog.tick(), "watching")
        self.assertEqual(calls, [])

    def test_a_new_listener_reads_as_an_owner_restart(self) -> None:
        clock = FakeClock(0.0)
        dog, calls = build(wd.PROBE_HUNG, clock, pid=4242)
        clock.t = wd.BOOT_GRACE_S + 1
        # The pid is new, so this is a human bringing a server up. Stand down.
        self.assertEqual(dog.tick(), "watching")
        self.assertEqual(calls, [])

    def test_backoff_gates_the_second_attempt(self) -> None:
        clock = FakeClock(0.0)
        dog, calls = build(wd.PROBE_DOWN, clock)
        clock.t = wd.BOOT_GRACE_S + 1
        for _ in range(wd.FAILURES_TO_ACT):
            dog.tick()
        self.assertEqual(len(calls), 1)
        # Past the grace window but inside the backoff gap.
        clock.t = wd.BOOT_GRACE_S * 2 + wd.BACKOFF_BASE_S - 1
        states = [dog.tick() for _ in range(wd.FAILURES_TO_ACT)]
        self.assertEqual(states[-1], "backoff")
        self.assertEqual(len(calls), 1, "backoff must not be bypassed")

    def test_the_hourly_cap_stops_restarting_entirely(self) -> None:
        clock = FakeClock(0.0)
        dog, calls = build(wd.PROBE_DOWN, clock)
        clock.t = 200.0
        dog._restart_times = [0.0] * wd.MAX_RESTARTS_PER_HOUR
        dog._grace_until = 0.0
        states = [dog.tick() for _ in range(wd.FAILURES_TO_ACT)]
        self.assertEqual(states[-1], "capped")
        self.assertEqual(calls, [])

    def test_the_kill_switch_idles_the_loop(self) -> None:
        clock = FakeClock(0.0)
        calls: list[int] = []
        dog = wd.Watchdog(
            prober=lambda: wd.PROBE_DOWN,
            restarter=lambda: calls.append(1) or True,
            clock=clock,
            heartbeat=lambda state, restarts: None,
            disabled=lambda: True,
            pid_reader=lambda: None,
        )
        clock.t = 5000.0
        for _ in range(10):
            self.assertEqual(dog.tick(), "disabled")
        self.assertEqual(calls, [])

    def test_failing_eyes_do_not_crash_the_loop(self) -> None:
        clock = FakeClock(0.0)

        def broken_reader() -> int | None:
            raise OSError("netstat is having a day")

        dog = wd.Watchdog(
            prober=lambda: wd.PROBE_DOWN,
            restarter=lambda: True,
            clock=clock,
            heartbeat=lambda state, restarts: None,
            disabled=lambda: False,
            pid_reader=broken_reader,
        )
        clock.t = wd.BOOT_GRACE_S + 1
        self.assertEqual(dog.tick(), "failing")


class GuardTests(unittest.TestCase):
    def test_an_empty_image_guard_never_authorises_a_kill(self) -> None:
        # The documented safe setting for a first run on a machine you care
        # about: no process image can ever match, so nothing is ever killed.
        self.assertFalse(wd.pid_image_matches(1, guard=""))

    def test_an_unreadable_heartbeat_reads_as_dead(self) -> None:
        self.assertFalse(wd.heartbeat_is_live(Path("no_such_heartbeat.json")))


if __name__ == "__main__":
    unittest.main()
