import os, sqlite3, threading, time
from datetime import datetime, timedelta

DB_FILE = os.getenv("HISTORY_DB_FILE", "/home/sasha/powerwall/history.db")
RETENTION_DAYS = int(os.getenv("HISTORY_RETENTION_DAYS", "30"))
RANGES_SECONDS = {"30m": 1800, "2h": 7200, "8h": 28800, "24h": 86400}
_db_lock = threading.Lock()
_last_cleanup_ts = 0.0

def _get_conn():
    os.makedirs(os.path.dirname(os.path.abspath(DB_FILE)), exist_ok=True)
    conn = sqlite3.connect(DB_FILE, timeout=15.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn

def init_db():
    with _db_lock:
        conn = _get_conn()
        try:
            conn.execute('''CREATE TABLE IF NOT EXISTS telemetry_history (
                ts INTEGER PRIMARY KEY, time_str TEXT NOT NULL, level REAL,
                load_kw REAL, site_kw REAL, battery_kw REAL,
                v1 REAL, v2 REAL, v3 REAL, deye_soc INTEGER, deye_load REAL)''')
            cols = {r[1] for r in conn.execute("PRAGMA table_info(telemetry_history)").fetchall()}
            for c, t in (("deye_soc","INTEGER"),("deye_load","REAL"),("v1","REAL"),("v2","REAL"),("v3","REAL"),("load_kw","REAL"),("site_kw","REAL"),("battery_kw","REAL"),("level","REAL")):
                if c not in cols:
                    conn.execute(f"ALTER TABLE telemetry_history ADD COLUMN {c} {t}")
            if "load" in cols and "load_kw" in cols:
                conn.execute("UPDATE telemetry_history SET load_kw = COALESCE(load_kw, load), site_kw = COALESCE(site_kw, site), battery_kw = COALESCE(battery_kw, battery) WHERE load_kw IS NULL OR site_kw IS NULL OR battery_kw IS NULL")
            conn.execute("CREATE TABLE IF NOT EXISTS energy_daily (day_key TEXT PRIMARY KEY, kwh REAL NOT NULL DEFAULT 0.0)")
            conn.execute("CREATE TABLE IF NOT EXISTS energy_monthly (month_key TEXT PRIMARY KEY, kwh REAL NOT NULL DEFAULT 0.0)")
            conn.commit()
        finally:
            conn.close()

init_history_db = init_db

def cleanup_old_history(retention_days=None):
    days = int(retention_days) if retention_days is not None else RETENTION_DAYS
    cutoff = int(time.time()) - (days * 86400)
    with _db_lock:
        conn = _get_conn()
        try:
            conn.execute("DELETE FROM telemetry_history WHERE ts < ?", (cutoff,))
            conn.commit()
        finally:
            conn.close()

def insert_point(point):
    global _last_cleanup_ts
    now_ts = int(point["ts"])
    with _db_lock:
        conn = _get_conn()
        try:
            conn.execute('''INSERT OR REPLACE INTO telemetry_history
                (ts, time_str, level, load_kw, site_kw, battery_kw, v1, v2, v3, deye_soc, deye_load)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                (now_ts, point.get("time", ""), point.get("level"), point.get("load"),
                 point.get("site"), point.get("battery"), point.get("v1"), point.get("v2"),
                 point.get("v3"), point.get("deye_soc"), point.get("deye_load")))
            if (now_ts - _last_cleanup_ts) >= 3600:
                conn.execute("DELETE FROM telemetry_history WHERE ts < ?", (now_ts - RETENTION_DAYS * 86400,))
                _last_cleanup_ts = float(now_ts)
            conn.commit()
        finally:
            conn.close()

append_history_point = insert_point

def get_filtered_history(range_key="2h"):
    seconds = RANGES_SECONDS.get(range_key, 7200)
    cutoff_ts = int(time.time()) - seconds
    with _db_lock:
        conn = _get_conn()
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(telemetry_history)").fetchall()}
            l_expr = "COALESCE(load_kw, load)" if "load" in cols else "load_kw"
            s_expr = "COALESCE(site_kw, site)" if "site" in cols else "site_kw"
            b_expr = "COALESCE(battery_kw, battery)" if "battery" in cols else "battery_kw"
            q = f"SELECT ts, time_str, level, {l_expr}, {s_expr}, {b_expr}, v1, v2, v3, deye_soc, deye_load FROM telemetry_history"
            rows = conn.execute(f"{q} WHERE ts >= ? ORDER BY ts ASC", (cutoff_ts,)).fetchall()
            if not rows:
                rows = conn.execute(f"{q} ORDER BY ts DESC LIMIT ?", (max(1, seconds // 5),)).fetchall()
                rows.reverse()
            if len(rows) > 360:
                step = len(rows) / 360
                sampled = [rows[int(i * step)] for i in range(360)]
                if sampled[-1] != rows[-1]:
                    sampled.append(rows[-1])
                rows = sampled
            return [{"ts": r[0], "time": r[1], "level": r[2], "load": r[3], "site": r[4],
                     "battery": r[5], "v1": r[6], "v2": r[7], "v3": r[8], "deye_soc": r[9], "deye_load": r[10]} for r in rows]
        finally:
            conn.close()

def add_energy_delta(day_key, month_key, kwh_delta):
    if kwh_delta <= 0:
        return
    with _db_lock:
        conn = _get_conn()
        try:
            conn.execute('''INSERT INTO energy_daily (day_key, kwh) VALUES (?, ?)
                ON CONFLICT(day_key) DO UPDATE SET kwh = ROUND(energy_daily.kwh + excluded.kwh, 6)''', (day_key, round(kwh_delta, 6)))
            conn.execute('''INSERT INTO energy_monthly (month_key, kwh) VALUES (?, ?)
                ON CONFLICT(month_key) DO UPDATE SET kwh = ROUND(energy_monthly.kwh + excluded.kwh, 6)''', (month_key, round(kwh_delta, 6)))
            conn.commit()
        finally:
            conn.close()

record_energy_delta = add_energy_delta

def get_energy_summary():
    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    y_dt = now - timedelta(days=1)
    db_dt = now - timedelta(days=2)
    curr_m = now.strftime("%Y-%m")
    prev_m_dt = now.replace(day=1) - timedelta(days=1)
    prev_m = prev_m_dt.strftime("%Y-%m")
    with _db_lock:
        conn = _get_conn()
        try:
            d_map = dict(conn.execute("SELECT day_key, kwh FROM energy_daily WHERE day_key IN (?, ?, ?)",
                (db_dt.strftime("%Y-%m-%d"), y_dt.strftime("%Y-%m-%d"), today_str)).fetchall())
            m_map = dict(conn.execute("SELECT month_key, kwh FROM energy_monthly WHERE month_key IN (?, ?)", (prev_m, curr_m)).fetchall())
        finally:
            conn.close()
    return {
        "prev_month_label": prev_m_dt.strftime("%m.%Y"), "prev_month_kwh": f"{m_map.get(prev_m, 0.0):.2f}",
        "curr_month_label": now.strftime("%m.%Y"), "curr_month_kwh": f"{m_map.get(curr_m, 0.0):.2f}",
        "day_before_label": db_dt.strftime("%d.%m"), "day_before_kwh": f"{d_map.get(db_dt.strftime('%Y-%m-%d'), 0.0):.2f}",
        "yesterday_label": y_dt.strftime("%d.%m"), "yesterday_kwh": f"{d_map.get(y_dt.strftime('%Y-%m-%d'), 0.0):.2f}",
        "today_label": now.strftime("%d.%m"), "today_kwh": f"{d_map.get(today_str, 0.0):.2f}"
    }

def get_energy_export_rows():
    rows = []
    with _db_lock:
        conn = _get_conn()
        try:
            for mk, kwh in conn.execute("SELECT month_key, kwh FROM energy_monthly ORDER BY month_key DESC").fetchall():
                rows.append(["Місяць", mk, round(float(kwh), 3)])
            for dk, kwh in conn.execute("SELECT day_key, kwh FROM energy_daily ORDER BY day_key DESC").fetchall():
                rows.append(["Доба", dk, round(float(kwh), 3)])
        finally:
            conn.close()
    return ["Тип періоду", "Період", "Спожито (кВт·год)"], rows

def get_telemetry_export_rows(hours=24):
    cutoff_ts = int(time.time()) - (max(1, int(hours)) * 3600)
    rows = []
    with _db_lock:
        conn = _get_conn()
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(telemetry_history)").fetchall()}
            l_expr = "COALESCE(load_kw, load)" if "load" in cols else "load_kw"
            s_expr = "COALESCE(site_kw, site)" if "site" in cols else "site_kw"
            b_expr = "COALESCE(battery_kw, battery)" if "battery" in cols else "battery_kw"
            for r in conn.execute(f"SELECT ts, level, deye_soc, {l_expr}, {s_expr}, {b_expr}, deye_load, v1, v2, v3 FROM telemetry_history WHERE ts >= ? ORDER BY ts ASC", (cutoff_ts,)).fetchall():
                rows.append([datetime.fromtimestamp(r[0]).strftime("%Y-%m-%d %H:%M:%S"), r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9]])
        finally:
            conn.close()
    return ["Дата і час", "Заряд Powerwall (%)", "Заряд Deye (%)", "Будинок (кВт)", "Мережа (кВт)", "Батарея PW (кВт)", "Навантаження Deye (кВт)", "Фаза L1 (В)", "Фаза L2 (В)", "Фаза L3 (В)"], rows
