import json
import math
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests


BASE_DIR = Path(__file__).resolve().parent

SAVE_PATH = (
    BASE_DIR
    / "data"
    / "historical"
    / "weather_history.json"
)

KST = ZoneInfo("Asia/Seoul")

API_URL = "https://api.open-meteo.com/v1/forecast"

API_PARAMS = {
    "latitude": 37.5665,
    "longitude": 126.9780,
    "daily": (
        "temperature_2m_max,"
        "temperature_2m_min,"
        "temperature_2m_mean"
    ),
    "past_days": 7,
    "forecast_days": 1,
    "temperature_unit": "celsius",
    "timezone": "Asia/Seoul",
}


def fetch_historical_weather():

    response = requests.get(
        API_URL,
        params=API_PARAMS,
        timeout=15,
    )

    response.raise_for_status()

    fetched_at = datetime.now(KST)
    raw = response.json()

    if raw["timezone"] != "Asia/Seoul":
        raise ValueError("Unexpected timezone")

    daily = raw["daily"]
    units = raw["daily_units"]

    dates = daily["time"]
    maximum = daily["temperature_2m_max"]
    minimum = daily["temperature_2m_min"]
    average = daily["temperature_2m_mean"]

    if not (
        len(dates)
        == len(maximum)
        == len(minimum)
        == len(average)
    ):
        raise ValueError("Daily array length mismatch")

    for key in (
        "temperature_2m_max",
        "temperature_2m_min",
        "temperature_2m_mean",
    ):
        if units[key] != "°C":
            raise ValueError("Unexpected unit")

    today = fetched_at.date()

    expected_dates = [
        (today - timedelta(days=i)).isoformat()
        for i in range(7, 0, -1)
    ]

    records = []

    for date, high, low, mean in zip(
        dates,
        maximum,
        minimum,
        average,
    ):

        if date not in expected_dates:
            continue

        values = (high, low, mean)

        if not all(
            type(value) in (int, float)
            and math.isfinite(value)
            for value in values
        ):
            raise ValueError(
                f"Invalid temperature: {date}"
            )

        if not low <= mean <= high:
            raise ValueError(
                f"Invalid temperature range: {date}"
            )

        records.append({
            "date": date,
            "max_temperature": high,
            "min_temperature": low,
            "mean_temperature": mean,
            "unit": "°C",
        })

    records.sort(key=lambda row: row["date"])

    if [row["date"] for row in records] != expected_dates:
        raise ValueError("Expected 7 complete past days")

    result = {
        "mode": "historical",
        "source_name": "Open-Meteo",
        "source_url": response.url,
        "record_timezone": "Asia/Seoul",
        "fetched_at": fetched_at.isoformat(),
        "count": len(records),
        "readings": records,
    }

    return result


def save_historical_weather(result):

    SAVE_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temporary_path = SAVE_PATH.with_suffix(".tmp")

    temporary_path.write_text(
        json.dumps(
            result,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    temporary_path.replace(SAVE_PATH)


def load_historical_weather():

    if not SAVE_PATH.exists():
        return None

    return json.loads(
        SAVE_PATH.read_text(encoding="utf-8")
    )


if __name__ == "__main__":

    result = fetch_historical_weather()

    save_historical_weather(result)

    print("===== HISTORICAL WEATHER =====")

    print(json.dumps(
        result,
        ensure_ascii=False,
        indent=2,
    ))

    print()
    print("[SUCCESS] Historical API request completed.")
    print("[SUCCESS] Historical data validation passed.")
    print("[SUCCESS] Seven daily records saved.")
    print("Saved file:", SAVE_PATH)
