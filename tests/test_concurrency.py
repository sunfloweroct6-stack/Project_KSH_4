import sys
import json
import tempfile
import multiprocessing

from pathlib import Path
from unittest.mock import patch

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1])
)

import requests
import monitor
import database
import collect_live


PROCESSES = 6
CALLS = 40


def reading(day):
    return {
        "signal_id": "seoul-temperature",
        "normalized_value": float(day),
        "unit": "°C",
        "source_name": "Open-Meteo",
        "source_url": "https://api.open-meteo.com/v1/forecast",
        "source_time": f"2026-11-{day:02d}T12:00:00+09:00",
        "fetched_at": f"2026-11-{day:02d}T12:01:00+09:00",
        "record_timezone": "Asia/Seoul",
        "record_date": f"2026-11-{day:02d}",
    }


def hammer_status(_):
    for _ in range(CALLS):
        monitor.save_status("live", "timeout")


def hammer_collect(index):
    # Each process "collects" a different day and one failure.
    for step in range(5):
        day = index * 5 + step + 1

        with patch.object(
            collect_live,
            "fetch_live_reading",
            return_value=({}, reading(day)),
        ):
            collect_live.collect_once()

        with patch.object(
            collect_live,
            "fetch_live_reading",
            side_effect=requests.exceptions.Timeout(),
        ):
            collect_live.collect_once()


def run_pool(function):
    context = multiprocessing.get_context("fork")

    with context.Pool(PROCESSES) as pool:
        pool.map(function, range(PROCESSES))


def run_tests():

    with tempfile.TemporaryDirectory() as directory:

        root = Path(directory)

        with patch.object(
            monitor, "STATUS_DIR", root / "monitor"
        ), patch.dict(
            database.DB_PATHS,
            {"live": root / "readings.db"}
        ):

            print("===== CROSS-PROCESS STATUS WRITES =====")

            run_pool(hammer_status)

            state = monitor.load_status("live")
            expected = PROCESSES * CALLS

            assert state["total_failures"] == expected, (
                state["total_failures"], expected
            )
            assert state["consecutive_failures"] == expected

            print(
                f"[PASS] No lost updates: {expected}/{expected} failures"
            )

            path = monitor.status_path("live")
            json.loads(path.read_text(encoding="utf-8"))

            leftovers = list(path.parent.glob("*.tmp"))
            assert leftovers == [], leftovers

            print("[PASS] Status JSON valid; no leftover temp files")

            print("\n===== PARALLEL COLLECTORS: DB + STATUS =====")

            monitor.save_status("live", "none")
            before = monitor.load_status("live")["total_failures"]

            run_pool(hammer_collect)

            rows = database.get_history("live")
            days = {r["record_date"] for r in rows}

            assert len(rows) == PROCESSES * 5 == 30, len(rows)
            assert len(days) == 30

            print("[PASS] 30 distinct daily rows, none lost or duplicated")

            state = monitor.load_status("live")
            added = state["total_failures"] - before

            assert added == PROCESSES * 5, added

            print("[PASS] Every parallel failure counted:", added)

            assert not list(path.parent.glob("*.tmp"))

    print("\n[SUCCESS] All concurrency tests passed.")


if __name__ == "__main__":
    run_tests()
