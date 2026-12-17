import json
from pathlib import Path

from comparison import compare_readings
from live_adapter import validate_reading

BASE_DIR = Path(__file__).resolve().parent

SNAPSHOT_PATH = (
    BASE_DIR / "data/evaluation/sealed_readings.json"
)


def load_evaluation():
    with SNAPSHOT_PATH.open(
        "r", encoding="utf-8"
    ) as f:
        data = json.load(f)

    readings = data["readings"]

    if (
        data["mode"] != "evaluation"
        or data["synthetic"] is not False
        or data["count"] != 2
        or len(readings) != 2
    ):
        raise ValueError("Invalid evaluation snapshot")

    for reading in readings:
        validate_reading(reading)

    if len({
        row["record_date"] for row in readings
    }) != 2:
        raise ValueError("Duplicate evaluation dates")

    if data["comparison"] != compare_readings(readings):
        raise ValueError("Invalid comparison")

    return data
