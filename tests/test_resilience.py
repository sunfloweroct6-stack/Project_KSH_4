import sys
import json
import tempfile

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


READING = {
    "signal_id": "seoul-temperature",
    "normalized_value": 7.2,
    "unit": "°C",
    "source_name": "Open-Meteo",
    "source_url": "https://api.open-meteo.com/v1/forecast",
    "source_time": "2026-12-17T12:00:00+09:00",
    "fetched_at": "2026-12-17T12:01:00+09:00",
    "record_timezone": "Asia/Seoul",
    "record_date": "2026-12-17",
}


def run_tests():

    with tempfile.TemporaryDirectory() as directory:

        root = Path(directory)

        with patch.object(
            monitor, "STATUS_DIR", root / "monitor"
        ), patch.dict(
            database.DB_PATHS,
            {"live": root / "readings.db"}
        ):

            print("===== NORMAL COLLECTION =====")

            with patch.object(
                collect_live,
                "fetch_live_reading",
                return_value=({}, READING),
            ):
                state = collect_live.collect_once()

            assert state["freshness"] == "fresh"
            assert state["consecutive_failures"] == 0
            assert database.count_readings("live") == 1

            original = database.get_history("live")
            last_success = state["last_success"]

            print("[PASS] Normal collection and DB storage")

            print("\n===== CONNECTION FAILURE =====")

            with patch.object(
                collect_live,
                "fetch_live_reading",
                side_effect=requests.exceptions.ConnectionError(),
            ):
                state = collect_live.collect_once()

            assert state["freshness"] == "stale"
            assert state["error_code"] == "offline"
            assert state["consecutive_failures"] == 1
            assert state["total_failures"] == 1
            assert state["last_success"] == last_success
            assert state["outage_started_at"] is not None
            assert database.get_history("live") == original

            outage_start = state["outage_started_at"]

            print("[PASS] Connection failure handled")
            print("[PASS] Last good reading preserved")

            print("\n===== CONSECUTIVE TIMEOUT =====")

            with patch.object(
                collect_live,
                "fetch_live_reading",
                side_effect=requests.exceptions.Timeout(),
            ):
                state = collect_live.collect_once()

            assert state["error_code"] == "timeout"
            assert state["consecutive_failures"] == 2
            assert state["total_failures"] == 2
            assert state["outage_started_at"] == outage_start
            assert database.get_history("live") == original

            print("[PASS] Consecutive failures recorded")

            print("\n===== INVALID API RESPONSE =====")

            with patch(
                "live_adapter.requests.get"
            ) as mock_get:

                response = mock_get.return_value
                response.json.return_value = {}

                state = collect_live.collect_once()

            assert state["error_code"] == "schema_error"
            assert state["consecutive_failures"] == 3
            assert state["total_failures"] == 3
            assert database.get_history("live") == original

            print("[PASS] Invalid response rejected")
            print("[PASS] Database unchanged")

            print("\n===== STATUS PERSISTENCE =====")

            saved = monitor.load_status("live")

            assert saved["consecutive_failures"] == 3
            assert saved["outage_started_at"] == outage_start

            print("[PASS] Failure state persisted")

            print("\n===== MANUAL RECOVERY =====")

            recovered_reading = {
                **READING,
                "normalized_value": 8.1,
                "source_time": "2026-12-18T12:00:00+09:00",
                "fetched_at": "2026-12-18T12:01:00+09:00",
                "record_date": "2026-12-18",
            }

            with patch.object(
                collect_live,
                "fetch_live_reading",
                return_value=({}, recovered_reading),
            ):
                state = collect_live.collect_once()

            assert state["freshness"] == "fresh"
            assert state["error_code"] == "none"
            assert state["consecutive_failures"] == 0
            assert state["total_failures"] == 3
            assert state["recovery_count"] == 1
            assert state["last_recovery"] is not None
            assert state["outage_started_at"] is None
            assert database.count_readings("live") == 2
            assert original[0] in database.get_history("live")

            print("[PASS] Recovery recorded")
            print("[PASS] Previous daily record preserved")

            print("\n===== LEGACY STATUS COMPATIBILITY =====")

            legacy = {
                "channel": "historical",
                "freshness": "fresh",
                "error_code": "none",
                "last_attempt": None,
                "last_success": None,
                "message": "Legacy status",
            }

            path = monitor.status_path("historical")

            path.write_text(
                json.dumps(legacy),
                encoding="utf-8",
            )

            state = monitor.load_status("historical")

            assert state["freshness"] == "fresh"
            assert state["consecutive_failures"] == 0
            assert state["recovery_count"] == 0

            print("[PASS] Legacy status compatible")

    print("\n[SUCCESS] All resilience tests passed.")


if __name__ == "__main__":
    run_tests()
