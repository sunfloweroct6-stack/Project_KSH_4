"""
Ask the deployed dashboard to collect once, retrying until it succeeds.

Runs from a scheduler (GitHub Actions) because the free PythonAnywhere plan
has no always-on or scheduled task.  The retry timing reuses the same policy
as auto_collect.py (exponential back-off with jitter, slow probing for
auth/schema errors).

Environment:
  T05_COLLECT_URL            base URL of the dashboard (not secret)
  T05_COLLECT_TOKEN          shared secret (set as a CI secret, never printed)
  T05_COLLECT_MAX_MINUTES    total time budget, default 45

Exit codes: 0 collected, 1 still failing at the deadline,
            2 misconfiguration (bad token / endpoint disabled).
"""

import os
import random
import sys
import time

from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import requests  # noqa: E402

from auto_collect import Policy, next_delay  # noqa: E402

EXIT_OK = 0
EXIT_STILL_FAILING = 1
EXIT_MISCONFIGURED = 2
REQUEST_TIMEOUT = 60


def attempt(url, token):
    """One call. Returns (code, failures, fatal)."""

    try:
        response = requests.post(
            url.rstrip("/") + "/api/collect",
            headers={"X-Collect-Token": token},
            timeout=REQUEST_TIMEOUT,
        )

    except requests.RequestException as error:
        print(f"dashboard unreachable: {type(error).__name__}")
        return "offline", 0, False

    if response.status_code in (401, 404):
        print(f"endpoint refused (HTTP {response.status_code}); "
              "check the token and the server configuration")
        return "misconfigured", 0, True

    if response.status_code != 200:
        print(f"unexpected HTTP {response.status_code}")
        return "http_error", 0, False

    try:
        body = response.json()
    except ValueError:
        print("response was not JSON")
        return "http_error", 0, False

    code = body.get("error_code") or "none"
    print(
        f"collect result={code} "
        f"consecutive_failures={body.get('consecutive_failures')} "
        f"recovery_count={body.get('recovery_count')} "
        f"last_success={body.get('last_success')}"
    )

    return code, body.get("consecutive_failures", 0) or 0, False


def main(env=None, sleep=time.sleep, clock=time.monotonic, rng=None):
    env = os.environ if env is None else env

    url = env.get("T05_COLLECT_URL", "")
    token = env.get("T05_COLLECT_TOKEN", "")
    budget = float(env.get("T05_COLLECT_MAX_MINUTES", "45")) * 60

    if not url.startswith("https://") or not token:
        print("T05_COLLECT_URL (https) and T05_COLLECT_TOKEN are required")
        return EXIT_MISCONFIGURED

    rng = rng or random.Random()
    policy = Policy()
    started = clock()
    local_failures = 0
    tries = 0

    while True:
        tries += 1
        code, server_failures, fatal = attempt(url, token)

        if fatal:
            return EXIT_MISCONFIGURED

        if code == "none":
            print(f"collected after {tries} attempt(s)")
            return EXIT_OK

        local_failures = max(local_failures + 1, server_failures)
        delay = next_delay(code, local_failures, policy, rng)

        if clock() - started + delay > budget:
            print(f"still failing ({code}) after {tries} attempt(s); giving up")
            return EXIT_STILL_FAILING

        print(f"retrying in {delay:.0f}s")
        sleep(delay)


if __name__ == "__main__":
    sys.exit(main())
