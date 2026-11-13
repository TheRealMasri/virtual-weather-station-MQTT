"""Small SQLite repository, isolated behind functions for later PostgreSQL swap."""
from datetime import datetime, timedelta, timezone
from contextlib import contextmanager
from pathlib import Path
import sqlite3


SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id TEXT NOT NULL,
    sequence INTEGER NOT NULL,
    recorded_at TEXT NOT NULL,
    temperature_c REAL NOT NULL,
    humidity_pct REAL NOT NULL,
    pressure_hpa REAL NOT NULL,
    scenario TEXT NOT NULL,
    source TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_readings_time ON readings(recorded_at);
CREATE INDEX IF NOT EXISTS idx_readings_device ON readings(device_id, id);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recorded_at TEXT NOT NULL,
    device_id TEXT NOT NULL,
    alert_type TEXT NOT NULL,
    detail TEXT NOT NULL
);
"""


class Storage:
    def __init__(self, db_file: str | Path):
        self.db_file = Path(db_file)
        self.db_file.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.db_file, timeout=20)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def insert(self, reading: dict) -> None:
        with self._connect() as conn:
            conn.execute("""
                INSERT INTO readings
                    (device_id,sequence,recorded_at,temperature_c,humidity_pct,pressure_hpa,scenario,source)
                VALUES (:device_id,:sequence,:recorded_at,:temperature_c,:humidity_pct,:pressure_hpa,:scenario,:source)
            """, reading)

    def latest(self) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM readings ORDER BY id DESC LIMIT 1").fetchone()
            return dict(row) if row else None

    def previous_for(self, device_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM readings WHERE device_id=? ORDER BY id DESC LIMIT 1", (device_id,)).fetchone()
            return dict(row) if row else None

    def history(self, hours: float = 1, limit: int = 1500) -> list[dict]:
        start = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="milliseconds")
        with self._connect() as conn:
            rows = conn.execute("""
                SELECT * FROM (SELECT * FROM readings WHERE recorded_at >= ?
                ORDER BY id DESC LIMIT ?) ORDER BY recorded_at ASC, id ASC
            """, (start, limit)).fetchall()
            return [dict(row) for row in rows]

    def recent(self, limit: int = 10) -> list[dict]:
        with self._connect() as conn:
            return [dict(row) for row in conn.execute("SELECT * FROM readings ORDER BY id DESC LIMIT ?", (limit,))]

    def count(self) -> int:
        with self._connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0]

    def alert(self, reading: dict, kind: str, detail: str) -> None:
        with self._connect() as conn:
            conn.execute("INSERT INTO alerts (recorded_at, device_id, alert_type, detail) VALUES (?, ?, ?, ?)",
                         (reading["recorded_at"], reading["device_id"], kind, detail))

    def recent_alerts(self, limit: int = 10) -> list[dict]:
        with self._connect() as conn:
            return [dict(row) for row in conn.execute("SELECT * FROM alerts ORDER BY id DESC LIMIT ?", (limit,))]

    def summary(self, hours: float) -> dict:
        start = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="milliseconds")
        with self._connect() as conn:
            row = conn.execute("""
                SELECT COUNT(*) AS count,
                MIN(temperature_c) AS min_temperature_c,
                MAX(temperature_c) AS max_temperature_c,
                AVG(temperature_c) AS avg_temperature_c,
                MIN(humidity_pct) AS min_humidity_pct,
                MAX(humidity_pct) AS max_humidity_pct,
                AVG(humidity_pct) AS avg_humidity_pct,
                MIN(pressure_hpa) AS min_pressure_hpa,
                MAX(pressure_hpa) AS max_pressure_hpa,
                AVG(pressure_hpa) AS avg_pressure_hpa
                FROM readings WHERE recorded_at >= ?
            """, (start,)).fetchone()
            if not row["count"]:
                return {"count": 0}
            first = conn.execute("SELECT pressure_hpa FROM readings WHERE recorded_at >= ? ORDER BY recorded_at ASC, id ASC LIMIT 1", (start,)).fetchone()[0]
            last = conn.execute("SELECT pressure_hpa FROM readings WHERE recorded_at >= ? ORDER BY recorded_at DESC, id DESC LIMIT 1", (start,)).fetchone()[0]
            fields = ("temperature_c", "humidity_pct", "pressure_hpa")
            return {
                "count": row["count"],
                "min": {k: round(row[f"min_{k}"], 2) for k in fields},
                "max": {k: round(row[f"max_{k}"], 2) for k in fields},
                "avg": {k: round(row[f"avg_{k}"], 2) for k in fields},
                "pressure_change_hpa": round(last - first, 2),
            }

    def stream_history(self, hours: float):
        """Yield all samples in the requested period without a 5,000-row cap."""
        start = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="milliseconds")
        with self._connect() as conn:
            for row in conn.execute("SELECT * FROM readings WHERE recorded_at >= ? ORDER BY recorded_at, id", (start,)):
                yield dict(row)
