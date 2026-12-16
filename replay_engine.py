import json
import math

from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from contextlib import closing

from jsonschema import (
    Draft202012Validator,
    FormatChecker,
    ValidationError,
)

from live_adapter import validate_reading

from database import (
    get_connection,
    init_db,
    save_reading,
    get_history,
)


BASE_DIR = Path(__file__).resolve().parent

FIXTURE_DIR = (
    BASE_DIR
    / "fixtures"
    / "aleph-t04"
    / "t04-real-information-board-public-v1"
)

KST = ZoneInfo("Asia/Seoul")

FIXTURES = {
    "T04-NORMAL-D1-A": "normal-d1-a.json",
    "T04-NORMAL-D1-B": "normal-d1-b.json",
    "T04-NORMAL-D2": "normal-d2.json",
    "T04-TIMEOUT": "timeout.json",
    "T04-AUTH-401": "auth-401.json",
    "T04-RATE-429": "rate-429.json",
    "T04-OFFLINE": "offline.json",
    "T04-SCHEMA-BREAK": "schema-break.json",
    "T04-RECOVER-D2": "recover-d2.json",
}


def validate_schema(data, filename):

    schema = json.loads(
        (FIXTURE_DIR / filename).read_text(
            encoding="utf-8"
        )
    )

    validator = Draft202012Validator(
        schema,
        format_checker=FormatChecker(),
    )

    validator.validate(data)


def load_fixture(fixture_id):

    if fixture_id not in FIXTURES:
        raise ValueError("Unknown fixture ID")

    path = (
        FIXTURE_DIR
        / "fixtures"
        / FIXTURES[fixture_id]
    )

    fixture = json.loads(
        path.read_text(encoding="utf-8")
    )

    validate_schema(
        fixture,
        "fixture.schema.json",
    )

    if fixture["fixture_id"] != fixture_id:
        raise ValueError("Fixture ID mismatch")

    return fixture


def init_replay():

    init_db("replay")

    with closing(get_connection("replay")) as conn:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS replay_state (
                    id INTEGER PRIMARY KEY,
                    state_json TEXT NOT NULL
                )
            """)


def save_state(state):

    init_replay()

    with closing(get_connection("replay")) as conn:
        with conn:
            conn.execute("""
                INSERT INTO replay_state (
                    id, state_json
                )
                VALUES (1, ?)
                ON CONFLICT(id) DO UPDATE SET
                    state_json = excluded.state_json
            """, (
                json.dumps(
                    state,
                    ensure_ascii=False,
                ),
            ))


def get_state():

    init_replay()

    with closing(get_connection("replay")) as conn:

        row = conn.execute("""
            SELECT state_json
            FROM replay_state
            WHERE id = 1
        """).fetchone()

    if row is None:
        return {
            "status": None,
            "current_reading": None,
            "last_delta": None,
            "last_comparison": {
                "state": "insufficient",
                "direction": None,
                "magnitude": None,
                "unit": None,
            },
            "last_run": None,
            "sequence": 0,
        }

    return json.loads(row["state_json"])


def reset_replay():

    init_replay()

    with closing(get_connection("replay")) as conn:
        with conn:
            conn.execute(
                "DELETE FROM daily_readings"
            )

            conn.execute(
                "DELETE FROM replay_state"
            )

    return get_snapshot()


def record_id(reading):

    return (
        "demo-"
        + reading["signal_id"]
        + "-"
        + reading["record_date"]
    )


def calculate_comparison(reading):

    previous = next(
        (
            row
            for row in get_history("replay")
            if (
                row["signal_id"]
                == reading["signal_id"]
                and row["record_date"]
                < reading["record_date"]
            )
        ),
        None,
    )

    result = {
        "state": "insufficient",
        "direction": None,
        "magnitude": None,
        "unit": None,
    }

    if previous is None:
        return result

    if previous["unit"] != reading["unit"]:
        result["state"] = "unit_mismatch"
        return result

    signed = (
        reading["normalized_value"]
        - previous["normalized_value"]
    )

    result["state"] = "comparable"

    if signed > 0:
        result["direction"] = "increase"
    elif signed < 0:
        result["direction"] = "decrease"
    else:
        result["direction"] = "unchanged"

    result["magnitude"] = abs(signed)
    result["unit"] = reading["unit"]

    return result


def classify_transport(transport):

    mode = transport["mode"]
    status = transport["status"]

    if mode == "offline":
        return "offline"

    if (
        mode == "timeout"
        or transport["delay_ms"]
        > transport["deadline_ms"]
    ):
        return "timeout"

    if status in (401, 403):
        return "auth"

    if status == 429:
        return "rate_limit"

    if status is None or not 200 <= status < 300:
        return "schema_error"

    return "none"


def validate_payload(reading):

    validate_reading(reading)

    if not math.isfinite(
        reading["normalized_value"]
    ):
        raise ValueError("Non-finite value")

    fetched_at = datetime.fromisoformat(
        reading["fetched_at"]
    )

    expected_date = (
        fetched_at.astimezone(KST)
        .date()
        .isoformat()
    )

    if reading["record_date"] != expected_date:
        raise ValueError("KST record date mismatch")


def run_fixture(fixture_id):

    fixture = load_fixture(fixture_id)
    state = get_state()

    transport = fixture["transport"]
    reading = fixture["payload"]

    error_code = classify_transport(
        transport
    )

    if error_code == "none":

        try:
            validate_payload(reading)

        except (
            ValidationError,
            ValueError,
            TypeError,
            KeyError,
        ):
            error_code = "schema_error"

    if error_code == "none":

        save_reading(
            reading,
            mode="replay",
        )

        comparison = calculate_comparison(
            reading
        )

        state["current_reading"] = reading
        state["last_comparison"] = comparison
        state["last_delta"] = comparison["magnitude"]

        state["status"] = {
            "freshness": "fresh",
            "error_code": "none",
        }

        outcome = "success"

    else:

        state["status"] = {
            "freshness": "stale",
            "error_code": error_code,
        }

        outcome = "error"

    validate_schema(
        state["status"],
        "reading-status.schema.json",
    )

    retry_after = transport["headers"].get(
        "retry-after"
    )

    state["sequence"] += 1

    state["last_run"] = {
        "fixture_id": fixture_id,
        "virtual_now": fixture["virtual_now"],
        "outcome": outcome,
        "error_code": error_code,
        "retry_after_seconds": (
            int(retry_after)
            if retry_after is not None
            else None
        ),
    }

    save_state(state)

    return get_snapshot()


def get_snapshot():

    state = get_state()

    rows = get_history("replay")

    for row in rows:
        row["record_id"] = record_id(row)

    current = state["current_reading"]

    return {
        "mode": "replay",
        "synthetic": True,
        "schema_version":
            "aleph-t04-evaluation-state-v1",
        "daily_readings": rows,
        "row_count": len(rows),
        "stored_value": (
            current["normalized_value"]
            if current is not None
            else None
        ),
        **state,
    }


if __name__ == "__main__":

    init_replay()

    print("[SUCCESS] Replay engine initialized.")

    print(json.dumps(
        get_snapshot(),
        ensure_ascii=False,
        indent=2,
    ))
