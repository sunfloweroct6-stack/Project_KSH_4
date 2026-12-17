import os
import sys
import signal
import random
import tempfile

from datetime import datetime, timedelta

from pathlib import Path
from threading import Event
from unittest.mock import patch

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1])
)

import requests
import monitor
import database
import collect_live
import auto_collect

from auto_collect import Policy, next_delay


def reading(day, value):
    return {
        "signal_id": "seoul-temperature",
        "normalized_value": value,
        "unit": "°C",
        "source_name": "Open-Meteo",
        "source_url": "https://api.open-meteo.com/v1/forecast",
        "source_time": f"2026-12-{day:02d}T12:00:00+09:00",
        "fetched_at": f"2026-12-{day:02d}T12:01:00+09:00",
        "record_timezone": "Asia/Seoul",
        "record_date": f"2026-12-{day:02d}",
    }


def timeout():
    return requests.exceptions.Timeout()


def offline():
    return requests.exceptions.ConnectionError()


def http(status):
    response = requests.Response()
    response.status_code = status
    return requests.exceptions.HTTPError(response=response)


class Script:
    """Feeds fetch_live_reading one scripted outcome per call."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    def __call__(self):
        self.calls += 1
        outcome = self.outcomes.pop(0)

        if isinstance(outcome, BaseException):
            raise outcome

        return {}, outcome


class FakeWait:
    """Records requested delays instead of sleeping."""

    def __init__(self, stop, stop_after=None):
        self.stop = stop
        self.stop_after = stop_after
        self.delays = []

    def __call__(self, seconds):
        self.delays.append(seconds)

        if self.stop_after and len(self.delays) >= self.stop_after:
            self.stop.set()

        return self.stop.is_set()


def run_loop(script, policy=None, max_cycles=None, stop_after=None):
    stop = Event()
    wait = FakeWait(stop, stop_after)

    with patch.object(
        collect_live, "fetch_live_reading", script
    ), patch.object(
        auto_collect, "startup_delay", return_value=0.0
    ):
        attempts = auto_collect.run(
            policy=policy or Policy(jitter=0),
            stop=stop,
            max_cycles=max_cycles,
            wait=wait,
        )

    return attempts, wait.delays


def run_tests():

    with tempfile.TemporaryDirectory() as directory:

        root = Path(directory)

        with patch.object(
            monitor, "STATUS_DIR", root / "monitor"
        ), patch.dict(
            database.DB_PATHS,
            {"live": root / "readings.db"}
        ), patch.object(
            requests,
            "get",
            side_effect=AssertionError("real network call"),
        ):

            print("===== DELAY POLICY (PURE FUNCTION) =====")

            p = Policy(jitter=0)

            assert next_delay("none", 0, p) == 3600
            assert [
                next_delay("timeout", n, p) for n in (1, 2, 3, 4)
            ] == [30, 60, 120, 240]
            assert next_delay("offline", 50, p) == 900
            assert next_delay("http_error", 10, p) == 900
            assert next_delay("rate_limit", 1, p) == 300
            assert next_delay("rate_limit", 99, p) == 3600
            assert next_delay("auth", 1, p) == 1800
            assert next_delay("auth", 99, p) == 1800
            assert next_delay("schema_error", 3, p) == 1800
            assert next_delay("unknown_code", 1, p) == 30

            print("[PASS] Backoff, caps and per-error policy")

            rng = random.Random(1)
            samples = [
                next_delay("timeout", 3, Policy(), rng)
                for _ in range(500)
            ]
            assert all(96 <= v <= 144 for v in samples)
            assert len(set(samples)) > 100

            print("[PASS] Jitter stays within +/-20%")

            print("\n===== OUTAGE THEN AUTOMATIC RECOVERY =====")

            day1 = reading(16, 5.0)
            day2 = reading(17, 7.5)

            # Seed one good day-1 record.
            with patch.object(
                collect_live,
                "fetch_live_reading",
                Script([day1]),
            ):
                collect_live.collect_once()

            seeded = database.get_history("live")
            assert len(seeded) == 1

            script = Script([
                timeout(),
                timeout(),
                offline(),
                http(503),
                day2,
                day2,
            ])

            attempts, delays = run_loop(script, max_cycles=6)

            state = monitor.load_status("live")

            assert attempts == 6
            assert script.calls == 6
            assert delays[:4] == [30, 60, 120, 240], delays

            print("[PASS] Retry delays during outage:", delays[:4])

            assert delays[4] == 3600
            print("[PASS] Normal interval resumes after recovery")

            assert state["freshness"] == "fresh"
            assert state["error_code"] == "none"
            assert state["consecutive_failures"] == 0
            assert state["outage_started_at"] is None
            assert state["total_failures"] == 4
            assert state["recovery_count"] == 1
            assert state["last_recovery"] is not None

            print("[PASS] Recovery state recorded")

            rows = database.get_history("live")
            assert len(rows) == 2
            assert any(
                r["record_date"] == "2026-12-16"
                and r["normalized_value"] == 5.0
                for r in rows
            )
            assert any(
                r["record_date"] == "2026-12-17"
                and r["normalized_value"] == 7.5
                for r in rows
            )

            print("[PASS] New data stored after recovery, old preserved")

        with patch.object(
            monitor, "STATUS_DIR", root / "monitor2"
        ), patch.dict(
            database.DB_PATHS,
            {"live": root / "readings2.db"}
        ), patch.object(
            requests,
            "get",
            side_effect=AssertionError("real network call"),
        ):

            print("\n===== DATA PRESERVED DURING OUTAGE =====")

            with patch.object(
                collect_live,
                "fetch_live_reading",
                Script([reading(16, 5.0)]),
            ):
                collect_live.collect_once()

            before = database.get_history("live")

            script = Script([timeout()] * 5)
            attempts, delays = run_loop(script, max_cycles=5)

            assert database.get_history("live") == before
            # no wait after the final cycle: 5 attempts -> 4 waits
            assert delays == [30, 60, 120, 240]

            state = monitor.load_status("live")
            assert state["consecutive_failures"] == 5
            assert state["freshness"] == "stale"

            print("[PASS] Rows unchanged across 5 failed retries")
            print("[PASS] Exact first-outage delays:", delays)

            print("\n===== NON-RETRYABLE ERRORS PROBE SLOWLY =====")

            script = Script([http(401)] * 3)
            _, delays = run_loop(script, max_cycles=3)

            assert delays == [1800, 1800]
            print("[PASS] auth probes at fixed slow interval")

            script = Script([ValueError("bad")] * 2)
            _, delays = run_loop(script, max_cycles=2)

            assert delays == [1800]
            print("[PASS] schema_error probes at fixed slow interval")

            # a success resets the persisted failure streak
            monitor.save_status("live", "none")

            script = Script([http(429)] * 3)
            _, delays = run_loop(script, max_cycles=3)

            assert delays == [300, 600], delays
            print("[PASS] rate_limit backs off slowly")

            print("\n===== UNEXPECTED COLLECTOR EXCEPTION =====")

            calls = []

            def exploding():
                calls.append(1)

                if len(calls) == 1:
                    raise OSError("disk full")

                return {
                    "error_code": "none",
                    "consecutive_failures": 0,
                }

            stop = Event()
            wait = FakeWait(stop)

            with patch.object(
                auto_collect, "startup_delay", return_value=0.0
            ):
                attempts = auto_collect.run(
                    policy=Policy(jitter=0),
                    stop=stop,
                    max_cycles=2,
                    collect=exploding,
                    wait=wait,
                )

            assert attempts == 2
            assert wait.delays[0] == 30
            print("[PASS] Loop survives an unexpected exception")

            print("\n===== RESTART DOES NOT HAMMER API =====")

            monitor.save_status("live", "none")
            monitor.save_status("live", "timeout")
            monitor.save_status("live", "timeout")

            now = datetime.fromisoformat(
                monitor.load_status("live")["last_attempt"]
            )

            soon = now + timedelta(seconds=20)

            wait_for = auto_collect.startup_delay(
                Policy(jitter=0),
                now=soon,
            )

            # 2 failures -> 60s back-off, 20s already elapsed
            assert round(wait_for) == 40, wait_for

            monitor.save_status("live", "none")

            assert auto_collect.startup_delay(Policy()) == 0.0

            print("[PASS] Startup honours remaining back-off")

        with patch.object(
            monitor, "STATUS_DIR", root / "monitor3"
        ), patch.dict(
            database.DB_PATHS,
            {"live": root / "readings3.db"}
        ), patch.object(
            requests,
            "get",
            side_effect=AssertionError("real network call"),
        ):

            print("\n===== GRACEFUL SHUTDOWN =====")

            script = Script([reading(17, 1.0)] * 10)
            attempts, delays = run_loop(
                script,
                stop_after=2,
            )

            assert attempts == 2
            assert script.calls == 2
            print("[PASS] Stop flag ends loop; no extra API call")

            stop = Event()
            previous = auto_collect.install_signal_handlers(stop)

            def wait_then_sigterm(seconds):
                signal.raise_signal(signal.SIGTERM)
                return stop.wait(0)

            try:
                with patch.object(
                    collect_live,
                    "fetch_live_reading",
                    Script([reading(17, 2.0)] * 10),
                ), patch.object(
                    auto_collect, "startup_delay", return_value=0.0
                ):
                    attempts = auto_collect.run(
                        policy=Policy(jitter=0),
                        stop=stop,
                        wait=wait_then_sigterm,
                    )

            finally:
                for sig, handler in previous.items():
                    signal.signal(sig, handler)

            assert attempts == 1 and stop.is_set()
            assert signal.getsignal(signal.SIGTERM) == previous[
                signal.SIGTERM
            ]

            print("[PASS] Real SIGTERM stops loop cleanly")

            real_wait = Event()

            def short_policy():
                return Policy(interval=0.05, jitter=0)

            with patch.object(
                collect_live,
                "fetch_live_reading",
                Script([reading(17, 3.0)] * 3),
            ):
                attempts = auto_collect.run(
                    policy=short_policy(),
                    stop=real_wait,
                    max_cycles=3,
                )

            assert attempts == 3
            print("[PASS] Real Event.wait path runs periodic cycles")

            print("\n===== SINGLE INSTANCE =====")

            with auto_collect.SingleInstance():
                try:
                    with auto_collect.SingleInstance():
                        raise AssertionError("second instance allowed")

                except OSError:
                    pass

            with auto_collect.SingleInstance():
                pass

            print("[PASS] Second collector rejected; lock released")

    print("\n[SUCCESS] All auto collect tests passed.")


if __name__ == "__main__":
    run_tests()
