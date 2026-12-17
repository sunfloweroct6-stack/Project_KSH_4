import json
import logging

from live_adapter import fetch_live_reading

from database import (
    save_reading,
    get_history,
    count_readings,
)

from monitor import classify_error, save_status


LOGGER = logging.getLogger(__name__)


def collect_once():
    """
    Perform one collection attempt.

    Return the monitor state after success or failure.
    Retry scheduling is handled by the caller.
    """

    try:
        _, reading = fetch_live_reading()

    except Exception as error:
        error_code = classify_error(error)

        LOGGER.warning(
            "Live API collection failed: %s",
            error_code,
        )

        return save_status("live", error_code)

    try:
        save_reading(reading, "live")

    except Exception:
        LOGGER.error("Live database write failed.")

        return save_status("live", "internal_error")

    return save_status("live", "none")


def main():
    print("===== LIVE DATA COLLECTION =====")

    state = collect_once()

    print()
    print("===== COLLECTION STATUS =====")
    print(json.dumps(
        state,
        ensure_ascii=False,
        indent=2,
    ))

    if state["error_code"] != "none":
        print("[WARNING] Collection failed.")
        print("[INFO] No new reading was committed.")

        return 1

    print("[SUCCESS] API request completed.")
    print("[SUCCESS] Schema validation passed.")
    print("[SUCCESS] Database transaction committed.")

    print()
    print("===== DATABASE HISTORY =====")
    print(json.dumps(
        get_history("live"),
        ensure_ascii=False,
        indent=2,
    ))

    print("Total records:", count_readings("live"))

    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(main())
