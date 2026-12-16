import sys
import hashlib

from pathlib import Path

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1])
)

from replay_engine import (
    reset_replay,
    run_fixture,
    load_fixture,
)

from database import DB_PATHS


def check(condition, message):

    if not condition:
        raise AssertionError(message)


def verify(fixture_id):

    fixture = load_fixture(fixture_id)
    expected = fixture["expected"]

    state = run_fixture(fixture_id)

    check(
        state["status"]["freshness"]
        == expected["freshness"],
        "Freshness mismatch",
    )

    check(
        state["status"]["error_code"]
        == expected["error_code"],
        "Error code mismatch",
    )

    check(
        state["row_count"]
        == expected["row_count"],
        "Row count mismatch",
    )

    check(
        state["stored_value"]
        == expected["stored_value"],
        "Stored value mismatch",
    )

    check(
        state["last_delta"]
        == expected["delta"],
        "Delta mismatch",
    )

    if "record_date" in expected:

        check(
            state["current_reading"]["record_date"]
            == expected["record_date"],
            "Record date mismatch",
        )

    print(
        f"[PASS] {fixture_id}"
        f" | {state['status']['freshness']}"
        f" / {state['status']['error_code']}"
        f" | value={state['stored_value']}"
        f" | rows={state['row_count']}"
        f" | delta={state['last_delta']}"
    )

    return state


def prepare_day1():

    reset_replay()

    first = verify("T04-NORMAL-D1-A")

    second = verify("T04-NORMAL-D1-B")

    check(
        first["daily_readings"][0]["record_id"]
        == second["daily_readings"][0]["record_id"],
        "Same-day record ID changed",
    )

    return second


live_before = hashlib.sha256(
    DB_PATHS["live"].read_bytes()
).hexdigest()


print("===== NORMAL DAILY STORAGE =====")

prepare_day1()

verify("T04-NORMAL-D2")


print()
print("===== FIVE FAILURE SCENARIOS =====")

failures = [
    "T04-TIMEOUT",
    "T04-AUTH-401",
    "T04-RATE-429",
    "T04-OFFLINE",
    "T04-SCHEMA-BREAK",
]

for fixture_id in failures:

    before = prepare_day1()

    after = verify(fixture_id)

    check(
        before["daily_readings"]
        == after["daily_readings"],
        "Failure modified stored records",
    )

    check(
        before["current_reading"]
        == after["current_reading"],
        "Last good reading changed",
    )

    print("[PASS] Last good reading preserved.")


print()
print("===== RECOVERY SCENARIO =====")

prepare_day1()

before = verify("T04-TIMEOUT")

after = verify("T04-RECOVER-D2")

check(
    after["row_count"]
    == before["row_count"] + 1,
    "Recovery did not add exactly one row",
)

check(
    after["last_comparison"]["direction"]
    == "increase",
    "Incorrect comparison direction",
)

check(
    after["last_comparison"]["magnitude"] == 15,
    "Incorrect comparison magnitude",
)

check(
    after["last_comparison"]["unit"] == "pt",
    "Incorrect comparison unit",
)

print("[PASS] Recovery added exactly one row.")
print("[PASS] Delta: increase 15 pt.")


print()
print("===== RESET AND DATA ISOLATION =====")

state = reset_replay()

check(
    state["row_count"] == 0,
    "Replay reset failed",
)

check(
    state["current_reading"] is None,
    "Replay current reading not cleared",
)

check(
    state["status"] is None,
    "Replay status not cleared",
)

live_after = hashlib.sha256(
    DB_PATHS["live"].read_bytes()
).hexdigest()

check(
    live_before == live_after,
    "LIVE database was modified",
)

print("[PASS] Replay reset completed.")
print("[PASS] LIVE database unchanged.")
print()
print("[SUCCESS] All replay scenarios passed.")
