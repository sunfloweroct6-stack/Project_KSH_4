import sys
import tempfile
import hashlib

from pathlib import Path
from unittest.mock import patch

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1])
)

import requests
import monitor
import app as web

from database import DB_PATHS, get_history
from historical_adapter import SAVE_PATH


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


live_before = digest(DB_PATHS["live"])
historical_before = digest(SAVE_PATH)

reading = get_history("live")[0]

with tempfile.TemporaryDirectory() as directory:

    monitor.STATUS_DIR = Path(directory)

    with web.app.test_client() as client:

        def status():
            response = client.get("/api/monitor/status")
            assert response.status_code == 200
            return response.get_json()

        assert client.get("/").status_code == 200
        print("[PASS] LIVE dashboard")

        assert client.get("/replay").status_code == 200
        print("[PASS] REPLAY dashboard")

        assert client.get("/api/historical").status_code == 200
        print("[PASS] Historical API")

        with patch.object(
            web,
            "fetch_live_reading",
            return_value=({}, reading),
        ), patch.object(web, "save_reading"):

            response = client.post("/refresh")
            assert response.status_code == 302

        assert status()["live"]["freshness"] == "fresh"
        print("[PASS] Normal LIVE response")

        last_success = status()["live"]["last_success"]

        with patch.object(
            web,
            "fetch_live_reading",
            side_effect=requests.exceptions.Timeout(),
        ):

            response = client.post("/refresh")
            assert response.status_code == 302

        result = status()

        assert result["live"]["freshness"] == "stale"
        assert result["live"]["error_code"] == "timeout"

        assert (
            result["live"]["last_success"]
            == last_success
        )

        print("[PASS] LIVE timeout and status persistence")

        with patch.object(
            web,
            "fetch_historical_weather",
            side_effect=requests.exceptions.ConnectionError(),
        ):

            response = client.post("/historical/refresh")
            assert response.status_code == 302

        result = status()

        assert result["historical"]["error_code"] == "offline"
        assert result["live"]["error_code"] == "timeout"

        print("[PASS] Independent historical failure")

        with patch.object(
            web,
            "fetch_live_reading",
            return_value=({}, reading),
        ), patch.object(web, "save_reading"):

            client.post("/refresh")

        result = status()

        assert result["live"]["freshness"] == "fresh"
        assert result["live"]["error_code"] == "none"

        assert result["historical"]["freshness"] == "stale"

        print("[PASS] LIVE recovery")
        print("[PASS] Channel isolation")

        assert client.get("/").status_code == 200
        print("[PASS] Monitor page rendering")


assert live_before == digest(DB_PATHS["live"])
assert historical_before == digest(SAVE_PATH)

print("[PASS] LIVE database unchanged")
print("[PASS] Historical data unchanged")

print("[SUCCESS] All monitor web tests passed.")
