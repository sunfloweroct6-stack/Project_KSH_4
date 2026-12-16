import json
import math
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from jsonschema import Draft202012Validator, FormatChecker


BASE_DIR = Path(__file__).resolve().parent

SCHEMA_PATH = (
    BASE_DIR
    / "fixtures"
    / "aleph-t04"
    / "t04-real-information-board-public-v1"
    / "normalized-reading.schema.json"
)

KST = ZoneInfo("Asia/Seoul")

API_URL = "https://api.open-meteo.com/v1/forecast"

API_PARAMS = {
    "latitude": 37.5665,
    "longitude": 126.9780,
    "current": "temperature_2m",
    "temperature_unit": "celsius",
    "timezone": "Asia/Seoul",
}


def validate_reading(reading):
    schema = json.loads(
        SCHEMA_PATH.read_text(encoding="utf-8")
    )

    validator = Draft202012Validator(
        schema,
        format_checker=FormatChecker()
    )

    validator.validate(reading)


def fetch_live_reading():
    response = requests.get(
        API_URL,
        params=API_PARAMS,
        timeout=10
    )

    fetched_at = datetime.now(KST)

    response.raise_for_status()

    raw_data = response.json()

    current = raw_data["current"]
    units = raw_data["current_units"]

    value = current["temperature_2m"]
    unit = units["temperature_2m"]

    if type(value) not in (int, float):
        raise ValueError("Invalid temperature value")

    if not math.isfinite(value):
        raise ValueError("Non-finite temperature value")

    if unit != "°C":
        raise ValueError("Unexpected temperature unit")

    if raw_data["timezone"] != "Asia/Seoul":
        raise ValueError("Unexpected source timezone")

    source_time = datetime.fromisoformat(
        current["time"]
    )

    if source_time.tzinfo is None:
        source_time = source_time.replace(tzinfo=KST)

    source_time = source_time.astimezone(KST)

    reading = {
        "signal_id": "seoul-temperature",
        "normalized_value": value,
        "unit": unit,
        "source_name": "Open-Meteo",
        "source_url": response.url,
        "source_time": source_time.isoformat(),
        "fetched_at": fetched_at.isoformat(),
        "record_timezone": "Asia/Seoul",
        "record_date": fetched_at.date().isoformat(),
    }

    validate_reading(reading)

    return raw_data, reading


if __name__ == "__main__":
    raw_data, reading = fetch_live_reading()

    print("===== RAW API RESPONSE =====")
    print(json.dumps(
        raw_data,
        ensure_ascii=False,
        indent=2
    ))

    print("\n===== NORMALIZED READING =====")
    print(json.dumps(
        reading,
        ensure_ascii=False,
        indent=2
    ))

    print("\n[SUCCESS] Live API request completed.")
    print("[SUCCESS] JSON Schema validation passed.")
