import json
import os
import sqlite3
import threading
import time

HISTORY_DB_FILE = os.getenv("HISTORY_DB_FILE", "/home/sasha/powerwall/history.db")
LEGACY_HISTORY_JSON = os.getenv("HISTORY_FILE", "/home/sasha/powerwall/history.json")
HISTORY_RETENTION_DAYS = int(os.getenv("HISTORY_RETENTION_DAYS", "30"))

RANGES_SECONDS = {
    "30m": 30 * 60,
    "2h": 2 * 60 * 60,
    "8h": 8 * 60 * 60,
    "24h": 24 * 60 * 60
}

_db_lock = threading.Lock()


def _get_conn():
    os.makedirs(os.path.dirname(HISTORY_DB_FILE), exist_ok=True)
    conn = sqlite3.connect(HISTORY_DB_FILE, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def init_history_db():
    with _db_lock:
        conn = _get_conn()
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS telemetry_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts INTEGER NOT NULL,
                    time_str TEXT NOT NULL,
                    level REAL,
                    load REAL,
                    site REAL,
                    battery REAL,
                    v1 REAL,
                    v2 REAL,
                    v3 REAL,
                    deye_soc REAL,
                    deye_load REAL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_telemetry_ts ON telemetry_history(ts);"
            )
            conn.commit()

            # Автоматична міграція зі старого history.json, якщо база порожня
            row = conn.execute("SELECT COUNT(*) AS cnt FROM telemetry_history").fetchone()
            if row and row["cnt"] == 0 and os.path.exists(LEGACY_HISTORY_JSON):
                try:
                    with open(LEGACY_HISTORY_JSON, "r", encoding="utf-8") as f:
                        legacy_items = json.load(f)
                    if isinstance(legacy_items, list) and legacy_items:
                        rows_to_insert = []
                        for item in legacy_items:
                            if not isinstance(item, dict) or "ts" not in item:
                                continue
                            rows_to_insert.append((
                                int(item.get("ts", 0)),
                                str(item.get("time", "")),
                                item.get("level"),
                                item.get("load"),
                                item.get("site"),
                                item.get("battery"),
                                item.get("v1"),
                                item.get("v2"),
                                item.get("v3"),
                                item.get("deye_soc"),
                                item.get("deye_load")
                            ))
                        if rows_to_insert:
                            conn.executemany(
                                """
                                INSERT INTO telemetry_history
                                (ts, time_str, level, load, site, battery, v1, v2, v3, deye_soc, deye_load)
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                                """,
                                rows_to_insert
                            )
                            conn.commit()
                    os.replace(LEGACY_HISTORY_JSON, LEGACY_HISTORY_JSON + ".migrated")
                except Exception:
                    pass
        finally:
            conn.close()


def append_history_point(point):
    with _db_lock:
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO telemetry_history
                (ts, time_str, level, load, site, battery, v1, v2, v3, deye_soc, deye_load)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(point.get("ts", int(time.time()))),
                    str(point.get("time", "")),
                    point.get("level"),
                    point.get("load"),
                    point.get("site"),
                    point.get("battery"),
                    point.get("v1"),
                    point.get("v2"),
                    point.get("v3"),
                    point.get("deye_soc"),
                    point.get("deye_load")
                )
            )
            conn.commit()
        finally:
            conn.close()


def cleanup_old_history():
    if HISTORY_RETENTION_DAYS <= 0:
        return
    cutoff = int(time.time() - HISTORY_RETENTION_DAYS * 86400)
    with _db_lock:
        conn = _get_conn()
        try:
            conn.execute("DELETE FROM telemetry_history WHERE ts < ?", (cutoff,))
            conn.commit()
        finally:
            conn.close()


def get_filtered_history(range_key="2h"):
    seconds = RANGES_SECONDS.get(range_key, 7200)
    cutoff_ts = int(time.time() - seconds)
    max_chart_points = 360

    with _db_lock:
        conn = _get_conn()
        try:
            cnt_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM telemetry_history WHERE ts >= ?",
                (cutoff_ts,)
            ).fetchone()
            total = cnt_row["cnt"] if cnt_row else 0

            if total == 0:
                fallback_limit = min(max_chart_points, seconds // 5)
                rows = conn.execute(
                    """
                    SELECT ts, time_str, level, load, site, battery, v1, v2, v3, deye_soc, deye_load
                    FROM telemetry_history
                    ORDER BY ts DESC
                    LIMIT ?
                    """,
                    (fallback_limit,)
                ).fetchall()
                rows = list(reversed(rows))
            elif total <= max_chart_points:
                rows = conn.execute(
                    """
                    SELECT ts, time_str, level, load, site, battery, v1, v2, v3, deye_soc, deye_load
                    FROM telemetry_history
                    WHERE ts >= ?
                    ORDER BY ts ASC
                    """,
                    (cutoff_ts,)
                ).fetchall()
            else:
                step = max(1, total // max_chart_points)
                rows = conn.execute(
                    """
                    SELECT ts, time_str, level, load, site, battery, v1, v2, v3, deye_soc, deye_load
                    FROM (
                        SELECT
                            ts, time_str, level, load, site, battery, v1, v2, v3, deye_soc, deye_load,
                            ROW_NUMBER() OVER (ORDER BY ts ASC) AS rn
                        FROM telemetry_history
                        WHERE ts >= ?
                    )
                    WHERE (rn - 1) % ? = 0 OR rn = ?
                    ORDER BY ts ASC
                    """,
                    (cutoff_ts, step, total)
                ).fetchall()

            return [
                {
                    "ts": r["ts"],
                    "time": r["time_str"],
                    "level": r["level"],
                    "load": r["load"],
                    "site": r["site"],
                    "battery": r["battery"],
                    "v1": r["v1"],
                    "v2": r["v2"],
                    "v3": r["v3"],
                    "deye_soc": r["deye_soc"],
                    "deye_load": r["deye_load"]
                }
                for r in rows
            ]
        finally:
            conn.close()
