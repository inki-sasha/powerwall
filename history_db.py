from datetime import datetime, timedelta
import json
import os
import sqlite3
import threading
import time

HISTORY_DB_FILE = os.getenv("HISTORY_DB_FILE", "/home/sasha/powerwall/history.db")
LEGACY_HISTORY_JSON = os.getenv("HISTORY_FILE", "/home/sasha/powerwall/history.json")
LEGACY_ENERGY_JSON = os.getenv("ENERGY_FILE", "/home/sasha/powerwall/energy_stats.json")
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

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS energy_daily (
                    day_key TEXT PRIMARY KEY,
                    kwh REAL NOT NULL DEFAULT 0.0
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS energy_monthly (
                    month_key TEXT PRIMARY KEY,
                    kwh REAL NOT NULL DEFAULT 0.0
                )
                """
            )
            conn.commit()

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

            d_cnt = conn.execute("SELECT COUNT(*) AS cnt FROM energy_daily").fetchone()["cnt"]
            m_cnt = conn.execute("SELECT COUNT(*) AS cnt FROM energy_monthly").fetchone()["cnt"]
            if d_cnt == 0 and m_cnt == 0 and os.path.exists(LEGACY_ENERGY_JSON):
                try:
                    with open(LEGACY_ENERGY_JSON, "r", encoding="utf-8") as f:
                        legacy_energy = json.load(f)
                    if isinstance(legacy_energy, dict):
                        daily_map = legacy_energy.get("daily", {})
                        monthly_map = legacy_energy.get("monthly", {})

                        if isinstance(daily_map, dict) and daily_map:
                            conn.executemany(
                                "INSERT OR REPLACE INTO energy_daily (day_key, kwh) VALUES (?, ?)",
                                [(str(k), round(float(v), 6)) for k, v in daily_map.items()]
                            )
                        if isinstance(monthly_map, dict) and monthly_map:
                            conn.executemany(
                                "INSERT OR REPLACE INTO energy_monthly (month_key, kwh) VALUES (?, ?)",
                                [(str(k), round(float(v), 6)) for k, v in monthly_map.items()]
                            )
                        conn.commit()
                    os.replace(LEGACY_ENERGY_JSON, LEGACY_ENERGY_JSON + ".migrated")
                except Exception:
                    pass
        finally:
            conn.close()


def add_energy_delta(day_key, month_key, kwh_delta):
    if kwh_delta <= 0:
        return
    with _db_lock:
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO energy_daily (day_key, kwh)
                VALUES (?, ?)
                ON CONFLICT(day_key) DO UPDATE SET kwh = ROUND(energy_daily.kwh + excluded.kwh, 6)
                """,
                (day_key, round(float(kwh_delta), 6))
            )
            conn.execute(
                """
                INSERT INTO energy_monthly (month_key, kwh)
                VALUES (?, ?)
                ON CONFLICT(month_key) DO UPDATE SET kwh = ROUND(energy_monthly.kwh + excluded.kwh, 6)
                """,
                (month_key, round(float(kwh_delta), 6))
            )
            conn.commit()
        finally:
            conn.close()


def get_energy_summary():
    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    yesterday_dt = now - timedelta(days=1)
    day_before_dt = now - timedelta(days=2)

    yesterday_str = yesterday_dt.strftime("%Y-%m-%d")
    day_before_str = day_before_dt.strftime("%Y-%m-%d")

    curr_month_str = now.strftime("%Y-%m")
    first_day_curr_month = now.replace(day=1)
    prev_month_dt = first_day_curr_month - timedelta(days=1)
    prev_month_str = prev_month_dt.strftime("%Y-%m")

    with _db_lock:
        conn = _get_conn()
        try:
            daily_rows = conn.execute(
                "SELECT day_key, kwh FROM energy_daily WHERE day_key IN (?, ?, ?)",
                (day_before_str, yesterday_str, today_str)
            ).fetchall()
            monthly_rows = conn.execute(
                "SELECT month_key, kwh FROM energy_monthly WHERE month_key IN (?, ?)",
                (prev_month_str, curr_month_str)
            ).fetchall()
        finally:
            conn.close()

    d = {r["day_key"]: r["kwh"] for r in daily_rows}
    m = {r["month_key"]: r["kwh"] for r in monthly_rows}

    return {
        "prev_month_label": prev_month_dt.strftime("%m.%Y"),
        "prev_month_kwh": f"{m.get(prev_month_str, 0.0):.2f}",
        "curr_month_label": now.strftime("%m.%Y"),
        "curr_month_kwh": f"{m.get(curr_month_str, 0.0):.2f}",
        "day_before_label": day_before_dt.strftime("%d.%m"),
        "day_before_kwh": f"{d.get(day_before_str, 0.0):.2f}",
        "yesterday_label": yesterday_dt.strftime("%d.%m"),
        "yesterday_kwh": f"{d.get(yesterday_str, 0.0):.2f}",
        "today_label": now.strftime("%d.%m"),
        "today_kwh": f"{d.get(today_str, 0.0):.2f}"
    }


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


def get_all_energy_rows():
    with _db_lock:
        conn = _get_conn()
        try:
            daily = conn.execute(
                "SELECT day_key, kwh FROM energy_daily ORDER BY day_key DESC"
            ).fetchall()
            monthly = conn.execute(
                "SELECT month_key, kwh FROM energy_monthly ORDER BY month_key DESC"
            ).fetchall()
            return (
                [(r["day_key"], round(float(r["kwh"]), 3)) for r in daily],
                [(r["month_key"], round(float(r["kwh"]), 3)) for r in monthly]
            )
        finally:
            conn.close()


def get_telemetry_export_rows(hours=24):
    cutoff_ts = int(time.time() - max(1, int(hours)) * 3600)
    with _db_lock:
        conn = _get_conn()
        try:
            rows = conn.execute(
                """
                SELECT ts, level, load, site, battery, v1, v2, v3, deye_soc, deye_load
                FROM telemetry_history
                WHERE ts >= ?
                ORDER BY ts ASC
                """,
                (cutoff_ts,)
            ).fetchall()
            result = []
            for r in rows:
                dt_str = datetime.fromtimestamp(r["ts"]).strftime("%Y-%m-%d %H:%M:%S")
                result.append((
                    dt_str,
                    r["level"],
                    r["load"],
                    r["site"],
                    r["battery"],
                    r["v1"],
                    r["v2"],
                    r["v3"],
                    r["deye_soc"],
                    r["deye_load"]
                ))
            return result
        finally:
            conn.close()
