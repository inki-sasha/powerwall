import json
import os
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
import pypowerwall

from deye_service import get_deye_snapshot
from voltage_automation import VoltageAutomation
from voltage_settings import load_voltage_settings

PW_HOST = os.getenv("PW_HOST", "192.168.91.1")
PW_PASSWORD = os.getenv("PW_PASSWORD", "")
PW_EMAIL = os.getenv("PW_EMAIL", "")
PW_GW_PWD = os.getenv("PW_GW_PWD", "")
PW_RSA_KEY_PATH = os.getenv("PW_RSA_KEY_PATH", "/home/sasha/powerwall/tedapi_rsa_private.pem")
POWERWALL_POLL_INTERVAL = float(os.getenv("POWERWALL_POLL_INTERVAL", "5.0"))

TG_BOT_TOKEN = os.getenv("TG_BOT_TOKEN", "")
TG_CHAT_ID = os.getenv("TG_CHAT_ID", "")
LOW_BATTERY_THRESHOLD = float(os.getenv("LOW_BATTERY_THRESHOLD", "20"))

HISTORY_FILE = os.getenv("HISTORY_FILE", "/home/sasha/powerwall/history.json")
ENERGY_FILE = os.getenv("ENERGY_FILE", "/home/sasha/powerwall/energy_stats.json")
MAX_POINTS = 17280

RANGES_SECONDS = {
    "30m": 30 * 60,
    "2h": 2 * 60 * 60,
    "8h": 8 * 60 * 60,
    "24h": 24 * 60 * 60
}


def create_powerwall_client():
    rsa_path = PW_RSA_KEY_PATH if (PW_RSA_KEY_PATH and os.path.exists(PW_RSA_KEY_PATH)) else None
    try:
        return pypowerwall.Powerwall(
            host=PW_HOST,
            password=PW_PASSWORD,
            email=PW_EMAIL,
            gw_pwd=PW_GW_PWD,
            rsa_key_path=rsa_path
        )
    except TypeError:
        return pypowerwall.Powerwall(
            host=PW_HOST,
            password=PW_PASSWORD,
            email=PW_EMAIL,
            gw_pwd=PW_GW_PWD
        )


pw = create_powerwall_client()

history_lock = threading.Lock()
energy_lock = threading.Lock()
worker_lock = threading.Lock()
worker_started = False


def send_telegram(text):
    if not TG_BOT_TOKEN or TG_BOT_TOKEN == "ВАШ_ТОКЕН_БОТА":
        return False, "Не вказано TG_BOT_TOKEN"
    if not TG_CHAT_ID or TG_CHAT_ID == "ВАШ_CHAT_ID":
        return False, "Не вказано TG_CHAT_ID"

    try:
        url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
        payload = urllib.parse.urlencode({
            "chat_id": TG_CHAT_ID,
            "text": text,
            "parse_mode": "HTML"
        }).encode("utf-8")

        req = urllib.request.Request(url, data=payload, method="POST")
        with urllib.request.urlopen(req, timeout=10) as resp:
            if resp.status == 200:
                return True, "Надіслано"
            return False, f"HTTP {resp.status}"
    except Exception as e:
        return False, str(e)


automation = VoltageAutomation(pw, send_telegram)


def set_powerwall_reserve(new_reserve):
    try:
        val = int(round(float(new_reserve)))
    except (TypeError, ValueError):
        return False, "Некоректне значення резерву"

    if val < 0 or val > 100:
        return False, "Резерв має бути в межах від 0 до 100%"

    try:
        if hasattr(pw, "set_reserve"):
            pw.set_reserve(val)
            automation.charge_paused = False
            automation.saved_reserve = None
            return True, f"Ліміт резерву встановлено на {val}%"
        return False, "Метод set_reserve не підтримується поточною версією pypowerwall"
    except Exception as e:
        return False, f"Помилка зміни резерву: {e}"


def get_phase_metrics():
    v1, v2, v3 = None, None, None
    i1, i2, i3 = None, None, None
    p1, p2, p3 = None, None, None

    try:
        vitals = pw.vitals() or {}
        if isinstance(vitals, str):
            vitals = json.loads(vitals)

        for key, val in vitals.items():
            if not isinstance(val, dict):
                continue
            if "TESYNC" in key or "METER_X_VL1N" in val or "ISLAND_VL1N_Main" in val:
                v1 = val.get("METER_X_VL1N") if val.get("METER_X_VL1N") is not None else val.get("ISLAND_VL1N_Main")
                v2 = val.get("METER_X_VL2N") if val.get("METER_X_VL2N") is not None else val.get("ISLAND_VL2N_Main")
                v3 = val.get("METER_X_VL3N") if val.get("METER_X_VL3N") is not None else val.get("ISLAND_VL3N_Main")

                i1 = val.get("METER_X_CTA_I")
                i2 = val.get("METER_X_CTB_I")
                i3 = val.get("METER_X_CTC_I")

                p1 = val.get("METER_X_CTA_InstRealPower")
                p2 = val.get("METER_X_CTB_InstRealPower")
                p3 = val.get("METER_X_CTC_InstRealPower")
                break
    except Exception:
        pass

    def fmt_num(val, digits=1, scale=1.0):
        if val is None:
            return None
        try:
            return round(float(val) * scale, digits)
        except (TypeError, ValueError):
            return None

    return (
        fmt_num(v1, 1), fmt_num(v2, 1), fmt_num(v3, 1),
        fmt_num(i1, 1), fmt_num(i2, 1), fmt_num(i3, 1),
        fmt_num(p1, 2, 0.001), fmt_num(p2, 2, 0.001), fmt_num(p3, 2, 0.001)
    )


def voltage_status_class(v):
    if v is None:
        return ""
    if v < 180:
        return "status-red"
    if v < 207 or v > 253:
        return "status-orange"
    return "status-green"


def load_json_file(path, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, type(default)) else default
        except Exception:
            return default
    return default


def save_json_file(path, data):
    try:
        tmp_file = path + ".tmp"
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":"))
        os.replace(tmp_file, path)
    except Exception:
        pass


history_data = load_json_file(HISTORY_FILE, [])[-MAX_POINTS:]
energy_stats = load_json_file(ENERGY_FILE, {"daily": {}, "monthly": {}})
if "daily" not in energy_stats:
    energy_stats["daily"] = {}
if "monthly" not in energy_stats:
    energy_stats["monthly"] = {}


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

    with energy_lock:
        d = energy_stats.get("daily", {})
        m = energy_stats.get("monthly", {})

        val_prev_month = m.get(prev_month_str, 0.0)
        val_curr_month = m.get(curr_month_str, 0.0)
        val_day_before = d.get(day_before_str, 0.0)
        val_yesterday = d.get(yesterday_str, 0.0)
        val_today = d.get(today_str, 0.0)

    return {
        "prev_month_label": prev_month_dt.strftime("%m.%Y"),
        "prev_month_kwh": f"{val_prev_month:.2f}",
        "curr_month_label": now.strftime("%m.%Y"),
        "curr_month_kwh": f"{val_curr_month:.2f}",
        "day_before_label": day_before_dt.strftime("%d.%m"),
        "day_before_kwh": f"{val_day_before:.2f}",
        "yesterday_label": yesterday_dt.strftime("%d.%m"),
        "yesterday_kwh": f"{val_yesterday:.2f}",
        "today_label": now.strftime("%d.%m"),
        "today_kwh": f"{val_today:.2f}"
    }


def get_filtered_history(range_key="2h"):
    seconds = RANGES_SECONDS.get(range_key, 7200)
    cutoff_ts = time.time() - seconds

    with history_lock:
        filtered = [p for p in history_data if p.get("ts", 0) >= cutoff_ts]
        if not filtered and history_data:
            fallback_count = min(len(history_data), seconds // 5)
            filtered = history_data[-fallback_count:]

    max_chart_points = 360
    if len(filtered) > max_chart_points:
        step = len(filtered) / max_chart_points
        sampled = [filtered[int(i * step)] for i in range(max_chart_points)]
        if sampled[-1] != filtered[-1]:
            sampled.append(filtered[-1])
        return sampled

    return filtered


def powerwall_worker():
    tick = 0
    last_grid_online = None
    offline_streak = 0
    online_streak = 0
    low_bat_alerted = False
    last_sample_ts = time.time()

    while True:
        started_at = time.monotonic()
        try:
            level = pw.level()
            reserve = pw.get_reserve()
            power_data = pw.power() or {}
            grid_status = pw.grid_status()
            v1, v2, v3, _, _, _, _, _, _ = get_phase_metrics()
            deye_now = get_deye_snapshot()

            v_settings = load_voltage_settings()
            automation.step(v1, level, reserve, v_settings)

            now_float = time.time()
            dt_sec = max(0.0, min(now_float - last_sample_ts, 30.0))
            last_sample_ts = now_float

            if level is not None:
                site_w = power_data.get("site", 0) or 0
                load_w = power_data.get("load", 0) or 0
                bat_w = power_data.get("battery", 0) or 0

                load_kwh_delta = (abs(load_w) * dt_sec) / 3600000.0
                now_dt = datetime.fromtimestamp(now_float)
                day_key = now_dt.strftime("%Y-%m-%d")
                month_key = now_dt.strftime("%Y-%m")

                with energy_lock:
                    energy_stats["daily"][day_key] = round(
                        energy_stats["daily"].get(day_key, 0.0) + load_kwh_delta, 6
                    )
                    energy_stats["monthly"][month_key] = round(
                        energy_stats["monthly"].get(month_key, 0.0) + load_kwh_delta, 6
                    )
                    if len(energy_stats["daily"]) > 40:
                        for old_k in sorted(energy_stats["daily"].keys())[:-40]:
                            del energy_stats["daily"][old_k]
                    if len(energy_stats["monthly"]) > 14:
                        for old_m in sorted(energy_stats["monthly"].keys())[:-14]:
                            del energy_stats["monthly"][old_m]

                deye_soc_pt = deye_now["soc_num"] if deye_now.get("online") else None
                deye_load_pt = None
                if deye_now.get("online"):
                    try:
                        deye_load_pt = round(float(deye_now.get("load_w", 0)) / 1000.0, 2)
                    except (TypeError, ValueError):
                        deye_load_pt = None

                now_ts = int(now_float)
                point = {
                    "ts": now_ts,
                    "time": now_dt.strftime("%H:%M:%S"),
                    "level": round(level, 1),
                    "load": round(abs(load_w) / 1000, 2),
                    "site": round(site_w / 1000, 2),
                    "battery": round(bat_w / 1000, 2),
                    "v1": v1,
                    "v2": v2,
                    "v3": v3,
                    "deye_soc": deye_soc_pt,
                    "deye_load": deye_load_pt
                }

                with history_lock:
                    history_data.append(point)
                    if len(history_data) > MAX_POINTS:
                        del history_data[:len(history_data) - MAX_POINTS]

                tick += 1
                if tick >= 12:
                    with history_lock:
                        save_json_file(HISTORY_FILE, history_data)
                    with energy_lock:
                        save_json_file(ENERGY_FILE, energy_stats)
                    tick = 0

                if grid_status is not None:
                    gs_str = str(grid_status).upper()
                    is_online = ("UP" in gs_str) or ("CONNECTED" in gs_str)

                    if last_grid_online is None:
                        last_grid_online = is_online
                    elif not is_online and last_grid_online:
                        offline_streak += 1
                        online_streak = 0
                        if offline_streak >= 2:
                            last_grid_online = False
                            offline_streak = 0
                            send_telegram(
                                f"⚡️ <b>Зникла зовнішня мережа!</b>\n"
                                f"🔋 Заряд Powerwall: <b>{round(level, 1)}%</b>\n"
                                f"🏠 Навантаження будинку: <b>{round(abs(load_w)/1000, 2)} кВт</b>"
                            )
                    elif is_online and not last_grid_online:
                        online_streak += 1
                        offline_streak = 0
                        if online_streak >= 2:
                            last_grid_online = True
                            online_streak = 0
                            send_telegram(
                                f"✅ <b>Зовнішню мережу відновлено!</b>\n"
                                f"🔋 Заряд Powerwall: <b>{round(level, 1)}%</b>"
                            )
                    else:
                        offline_streak = 0
                        online_streak = 0

                if level <= LOW_BATTERY_THRESHOLD and not low_bat_alerted:
                    low_bat_alerted = True
                    send_telegram(
                        f"🪫 <b>Низький заряд Powerwall: {round(level, 1)}%</b>\n"
                        f"🏠 Споживання будинку: <b>{round(abs(load_w)/1000, 2)} кВт</b>"
                    )
                elif level >= (LOW_BATTERY_THRESHOLD + 5) and low_bat_alerted:
                    low_bat_alerted = False

        except Exception:
            pass

        elapsed = time.monotonic() - started_at
        sleep_time = max(0.5, POWERWALL_POLL_INTERVAL - elapsed)
        time.sleep(sleep_time)


def start_powerwall_worker():
    global worker_started
    with worker_lock:
        if worker_started:
            return
        t = threading.Thread(target=powerwall_worker, name="PowerwallPoller", daemon=True)
        t.start()
        worker_started = True


def format_kw(watts):
    if watts is None:
        return "—"
    return f"{abs(watts) / 1000:.2f}"


def get_current_snapshot(range_key="2h"):
    level = pw.level()
    reserve = pw.get_reserve()
    power_data = pw.power() or {}
    grid_status = pw.grid_status()
    v1, v2, v3, i1, i2, i3, p1, p2, p3 = get_phase_metrics()
    energy_data = get_energy_summary()
    deye_data = get_deye_snapshot()

    site_w = power_data.get("site", 0) or 0
    load_w = power_data.get("load", 0) or 0
    bat_w = power_data.get("battery", 0) or 0

    if bat_w < -20:
        bat_status = "Заряджається"
        bat_class = "status-blue"
    elif bat_w > 20:
        bat_status = "Розряджається"
        bat_class = "status-orange"
    else:
        bat_status = "Очікування"
        bat_class = ""

    if site_w > 20:
        site_status = "Імпорт із мережі"
        site_class = "status-orange"
    elif site_w < -20:
        site_status = "Експорт у мережу"
        site_class = "status-green"
    else:
        site_status = "Не використовується"
        site_class = ""

    pw_online = level is not None
    level_num = round(level, 1) if pw_online else 0
    level_str = f"{level_num}" if pw_online else "—"
    reserve_num = int(round(reserve)) if reserve is not None else 0
    reserve_str = f"{reserve_num}" if reserve is not None else "—"

    gs_str = str(grid_status).upper() if grid_status is not None else ""
    grid_online = ("UP" in gs_str) or ("CONNECTED" in gs_str)

    return {
        "pw_online": pw_online,
        "grid_online": grid_online,
        "automation": automation.get_state(),
        "level": level_str,
        "level_num": level_num,
        "reserve": reserve_str,
        "reserve_num": reserve_num,
        "load_kw": format_kw(load_w),
        "bat_kw": format_kw(bat_w),
        "bat_status": bat_status,
        "bat_class": bat_class,
        "site_kw": format_kw(site_w),
        "site_status": site_status,
        "site_class": site_class,
        "v_l1": f"{v1}" if v1 is not None else "—",
        "v_l2": f"{v2}" if v2 is not None else "—",
        "v_l3": f"{v3}" if v3 is not None else "—",
        "v_l1_class": voltage_status_class(v1),
        "v_l2_class": voltage_status_class(v2),
        "v_l3_class": voltage_status_class(v3),
        "i_l1": f"{i1}" if i1 is not None else "—",
        "i_l2": f"{i2}" if i2 is not None else "—",
        "i_l3": f"{i3}" if i3 is not None else "—",
        "p_l1": f"{p1:.2f}" if p1 is not None else "—",
        "p_l2": f"{p2:.2f}" if p2 is not None else "—",
        "p_l3": f"{p3:.2f}" if p3 is not None else "—",
        "deye": deye_data,
        "energy": energy_data,
        "history": get_filtered_history(range_key),
        "updated_at": datetime.now().strftime("%H:%M:%S")
    }
