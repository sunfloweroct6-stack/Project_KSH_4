import sqlite3
from pathlib import Path
from contextlib import closing

from live_adapter import validate_reading


BASE_DIR = Path(__file__).resolve().parent

DB_PATHS = {
    "live": BASE_DIR / "data/live/readings.db",
    "replay": BASE_DIR / "data/replay/readings.db",
}


def get_connection(mode="live"):
    if mode not in DB_PATHS:
        raise ValueError("Invalid database mode")

    db_path = DB_PATHS[mode]
    db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(db_path, timeout=10)
    conn.row_factory = sqlite3.Row

    return conn


def init_db(mode="live"):
    with closing(get_connection(mode)) as conn:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS daily_readings (
                    signal_id TEXT NOT NULL,
                    normalized_value REAL NOT NULL,
                    unit TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    source_time TEXT,
                    fetched_at TEXT NOT NULL,
                    record_timezone TEXT NOT NULL,
                    record_date TEXT NOT NULL,

                    PRIMARY KEY (
                        signal_id,
                        record_date
                    )
                )
            """)


def save_reading(reading, mode="live"):
    validate_reading(reading)
    init_db(mode)

    with closing(get_connection(mode)) as conn:
        with conn:
            conn.execute("""
                INSERT INTO daily_readings (
                    signal_id,
                    normalized_value,
                    unit,
                    source_name,
                    source_url,
                    source_time,
                    fetched_at,
                    record_timezone,
                    record_date
                )
                VALUES (
                    :signal_id,
                    :normalized_value,
                    :unit,
                    :source_name,
                    :source_url,
                    :source_time,
                    :fetched_at,
                    :record_timezone,
                    :record_date
                )
                ON CONFLICT (
                    signal_id,
                    record_date
                )
                DO UPDATE SET
                    normalized_value = excluded.normalized_value,
                    unit = excluded.unit,
                    source_name = excluded.source_name,
                    source_url = excluded.source_url,
                    source_time = excluded.source_time,
                    fetched_at = excluded.fetched_at,
                    record_timezone = excluded.record_timezone
            """, reading)


def get_history(mode="live"):
    init_db(mode)

    with closing(get_connection(mode)) as conn:
        rows = conn.execute("""
            SELECT *
            FROM daily_readings
            ORDER BY record_date DESC, signal_id
        """).fetchall()

        return [dict(row) for row in rows]


def count_readings(mode="live"):
    init_db(mode)

    with closing(get_connection(mode)) as conn:
        result = conn.execute("""
            SELECT COUNT(*)
            FROM daily_readings
        """).fetchone()

        return result[0]


if __name__ == "__main__":
    init_db("live")

    print("[SUCCESS] Live database initialized.")
    print("Database:", DB_PATHS["live"])
    print("Total records:", count_readings("live"))
