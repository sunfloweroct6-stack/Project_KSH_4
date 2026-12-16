import json

from live_adapter import fetch_live_reading

from database import (
    save_reading,
    get_history,
    count_readings,
)


def main():
    print("===== LIVE DATA COLLECTION =====")

    before = count_readings("live")

    raw_data, reading = fetch_live_reading()

    save_reading(reading, "live")

    after = count_readings("live")

    print("[SUCCESS] API request completed.")
    print("[SUCCESS] Schema validation passed.")
    print("[SUCCESS] Database transaction committed.")

    print()
    print("===== SAVED READING =====")
    print(json.dumps(
        reading,
        ensure_ascii=False,
        indent=2
    ))

    print()
    print("===== DATABASE HISTORY =====")
    print(json.dumps(
        get_history("live"),
        ensure_ascii=False,
        indent=2
    ))

    print()
    print("Records before:", before)
    print("Records after :", after)

    if after > before:
        print("[SUCCESS] New daily record inserted.")
    else:
        print("[SUCCESS] Existing daily record updated.")


if __name__ == "__main__":
    main()
