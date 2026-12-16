import sys
import tempfile

from pathlib import Path

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1])
)

import requests
import monitor

from jsonschema import ValidationError


def http_error(code):

    response = requests.Response()
    response.status_code = code

    return requests.exceptions.HTTPError(
        response=response
    )


cases = [
    (
        requests.exceptions.Timeout(),
        "timeout",
    ),
    (
        http_error(401),
        "auth",
    ),
    (
        http_error(403),
        "auth",
    ),
    (
        http_error(429),
        "rate_limit",
    ),
    (
        requests.exceptions.ConnectionError(),
        "offline",
    ),
    (
        ValidationError("Invalid schema"),
        "schema_error",
    ),
    (
        http_error(503),
        "http_error",
    ),
    (
        RuntimeError("Internal failure"),
        "internal_error",
    ),
]


print("===== ERROR CLASSIFICATION =====")

for error, expected in cases:

    actual = monitor.classify_error(error)

    assert actual == expected

    print(f"[PASS] {expected}")


print()
print("===== STATUS PERSISTENCE =====")

with tempfile.TemporaryDirectory() as directory:

    monitor.STATUS_DIR = Path(directory)

    initial = monitor.load_status("live")

    assert initial["freshness"] == "unknown"

    normal = monitor.save_status("live", "none")

    assert normal["freshness"] == "fresh"

    last_success = normal["last_success"]

    print("[PASS] Normal status saved.")

    for code in (
        "timeout",
        "auth",
        "rate_limit",
        "offline",
        "schema_error",
    ):

        monitor.save_status("live", code)

        saved = monitor.load_status("live")

        assert saved["freshness"] == "stale"
        assert saved["error_code"] == code

        assert saved["last_success"] == last_success

        print(f"[PASS] Persistent status: {code}")

    recovered = monitor.save_status("live", "none")

    assert recovered["freshness"] == "fresh"
    assert recovered["error_code"] == "none"

    print("[PASS] Recovery status.")

    historical = monitor.load_status("historical")

    assert historical["freshness"] == "unknown"

    print("[PASS] Channel isolation.")


print()
print("[SUCCESS] All monitor tests passed.")
