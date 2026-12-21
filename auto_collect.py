"""
Automatic live collection with retry and recovery.

Wraps collect_live.collect_once() in a loop:

  * healthy        -> collect every `interval` seconds
  * transient fail -> exponential backoff with jitter (capped)
  * rate limited   -> slower backoff
  * auth / schema  -> retrying fast cannot help, so probe slowly
  * first success after an outage -> resume the normal interval

collect_once() never raises for API/DB failures and never writes a
reading on failure, so last-good data is preserved by construction.
This module only decides *when* to call it again.
"""

import argparse
import logging
import random
import signal
import sys
import time

from dataclasses import dataclass
from datetime import datetime
from threading import Event

import collect_live
import monitor

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX platforms
    fcntl = None


LOGGER = logging.getLogger(__name__)

TRANSIENT = frozenset(
    {"timeout", "offline", "http_error", "internal_error"}
)
PERSISTENT = frozenset({"auth", "schema_error"})

EXIT_OK = 0
EXIT_ALREADY_RUNNING = 3
EXIT_NOT_RECOVERED = 4


@dataclass(frozen=True)
class Policy:
    interval: float = 3600.0          # healthy cadence
    transient_base: float = 30.0      # 30s, 60s, 120s ...
    transient_cap: float = 900.0      # ... at most 15 min (4 calls/h)
    rate_limit_base: float = 300.0    # 5 min, 10 min ...
    rate_limit_cap: float = 3600.0    # ... at most 1 h
    persistent_interval: float = 1800.0  # slow probe: 2 calls/h
    jitter: float = 0.2               # +/-20 % on failure delays


def backoff(base, cap, failures):
    exponent = max(failures - 1, 0)
    return min(cap, base * (2 ** min(exponent, 30)))


def next_delay(error_code, failures, policy, rng=None):
    """
    Seconds to wait before the next attempt.

    `failures` is the consecutive failure count including the one
    that just happened.  rng=None gives the deterministic value.
    """

    if error_code == "none":
        return policy.interval

    if error_code == "rate_limit":
        delay = backoff(
            policy.rate_limit_base,
            policy.rate_limit_cap,
            failures,
        )

    elif error_code in PERSISTENT:
        delay = policy.persistent_interval

    else:  # transient and unknown codes
        delay = backoff(
            policy.transient_base,
            policy.transient_cap,
            failures,
        )

    if rng is not None and policy.jitter:
        delay *= rng.uniform(
            1 - policy.jitter,
            1 + policy.jitter,
        )

    return max(delay, 1.0)


def startup_delay(policy, now=None):
    """
    Remaining back-off carried over from a previous run, so a
    restart loop (for example systemd) cannot hammer a failing API.
    """

    state = monitor.load_status("live")

    code = state.get("error_code")
    failures = state.get("consecutive_failures", 0)
    last_attempt = state.get("last_attempt")

    if code in (None, "none") or failures <= 0 or not last_attempt:
        return 0.0

    try:
        elapsed = (
            (now or datetime.now(monitor.KST))
            - datetime.fromisoformat(last_attempt)
        ).total_seconds()
    except ValueError:
        return 0.0

    return max(next_delay(code, failures, policy) - elapsed, 0.0)


def run(*args, **kwargs):
    """Collect until stopped.  Returns the number of attempts made."""

    return run_detailed(*args, **kwargs)[0]


def run_detailed(
    policy=None,
    stop=None,
    max_cycles=None,
    collect=None,
    wait=None,
    rng=None,
    until_success=False,
    max_runtime=None,
    clock=time.monotonic,
):
    """
    Collect until stopped.  Returns (attempts, last_error_code).

    stop          : threading.Event; set it to finish after the current attempt.
    wait          : wait(seconds) -> True if stopped.  Injectable for tests.
    until_success : finish after the first successful collection (for a
                    scheduler that starts one run per day).
    max_runtime   : give up instead of waiting past this many seconds.
    """

    policy = policy or Policy()
    stop = stop or Event()
    collect = collect or collect_live.collect_once
    rng = rng or random.Random()

    if wait is None:
        def wait(seconds):
            return stop.wait(seconds)

    local_failures = 0
    attempts = 0
    code = None
    started = clock()

    # A scheduler-started run should try immediately.
    delay = 0.0 if until_success else startup_delay(policy)

    if delay > 0:
        LOGGER.info(
            "Previous outage detected; waiting %.0fs before first attempt.",
            delay,
        )

        if wait(delay):
            return attempts, code

    while not stop.is_set():

        try:
            state = collect()
            code = state["error_code"]
            failures = state.get("consecutive_failures", 0)

        except Exception:
            # collect_once() should not raise, but the loop must survive
            # (for example the status file itself cannot be written).
            LOGGER.exception("Unexpected collection error.")
            code = "internal_error"
            failures = local_failures + 1
            state = None

        attempts += 1

        if code == "none":
            if local_failures:
                LOGGER.info(
                    "API recovered after %d failed attempts; "
                    "resuming normal interval.",
                    local_failures,
                )

            local_failures = 0

        else:
            local_failures = max(local_failures + 1, failures)

            if code in PERSISTENT:
                LOGGER.error(
                    "%s will not fix itself; operator action needed. "
                    "Probing slowly.",
                    code,
                )

        delay = next_delay(
            code,
            local_failures if code != "none" else 0,
            policy,
            rng,
        )

        LOGGER.info(
            "attempt=%d result=%s next_in=%.0fs",
            attempts,
            code,
            delay,
        )

        if until_success and code == "none":
            break

        if max_cycles is not None and attempts >= max_cycles:
            break

        if (
            max_runtime is not None
            and clock() - started + delay > max_runtime
        ):
            LOGGER.error(
                "Still failing (%s); giving up after %.0fs.",
                code,
                clock() - started,
            )
            break

        if wait(delay):
            break

    return attempts, code


class SingleInstance:
    """Non-blocking exclusive lock so two collectors never run."""

    def __init__(self):
        self.handle = None

    def __enter__(self):
        if fcntl is None:
            return self

        monitor.STATUS_DIR.mkdir(parents=True, exist_ok=True)

        self.handle = open(
            monitor.STATUS_DIR / "auto_collect.lock",
            "a",
        )

        try:
            fcntl.flock(
                self.handle,
                fcntl.LOCK_EX | fcntl.LOCK_NB,
            )

        except OSError:
            self.handle.close()
            self.handle = None
            raise

        return self

    def __exit__(self, *exc):
        if self.handle is not None:
            fcntl.flock(self.handle, fcntl.LOCK_UN)
            self.handle.close()

        return False


def install_signal_handlers(stop):
    def handler(signum, frame):
        LOGGER.info("Signal %s received; stopping.", signum)
        stop.set()

    previous = {
        sig: signal.signal(sig, handler)
        for sig in (signal.SIGINT, signal.SIGTERM)
    }

    return previous


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Automatic live weather collection."
    )

    parser.add_argument(
        "--interval",
        type=float,
        default=Policy.interval,
        help="seconds between healthy collections (default 3600)",
    )

    parser.add_argument(
        "--max-cycles",
        type=int,
        default=None,
        help="stop after N attempts (default: run until stopped)",
    )

    parser.add_argument(
        "--until-success",
        action="store_true",
        help="exit after the first successful collection",
    )

    parser.add_argument(
        "--max-runtime",
        type=float,
        default=None,
        help="give up when the next retry would exceed N seconds",
    )

    args = parser.parse_args(argv)

    if args.interval < 60:
        parser.error("--interval must be at least 60 seconds")

    stop = Event()
    lock = SingleInstance()

    try:
        lock.__enter__()

    except OSError:
        print("[ERROR] Another auto_collect is already running.")
        return EXIT_ALREADY_RUNNING

    previous = install_signal_handlers(stop)

    try:
        attempts, code = run_detailed(
            policy=Policy(interval=args.interval),
            stop=stop,
            max_cycles=args.max_cycles,
            until_success=args.until_success,
            max_runtime=args.max_runtime,
        )

    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)

        lock.__exit__(None, None, None)

    print(f"[INFO] Stopped after {attempts} attempt(s).")

    if args.until_success and code != "none":
        return EXIT_NOT_RECOVERED

    return EXIT_OK


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    raise SystemExit(main())
