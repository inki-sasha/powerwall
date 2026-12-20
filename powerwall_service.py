import json
import os
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
import pypowerwall
from deye_service import get_deye_snapshot
from voltage_settings import load_voltage_settings
from voltage_automation import VoltageAutomation

PW_HOST = os.getenv("PW_HOST", "192.168.91.1")
PW_PASSWORD = os.getenv("PW_PASSWORD", "")
PW_EMAIL = os.getenv("PW_EMAIL", "")
PW_GW_PWD = os.getenv("PW_GW_PWD", "")
PW_RSA_KEY_PATH = os.getenv("PW_RSA_KEY_PATH", "/home/sasha/powerwall/tedapi_rsa_private.pem")
POWERWALL_POLL_INTERVAL = float(os.getenv("POWERWALL_POLL_INTERVAL", "5.0"))

TG_BOT_TOKEN = os.getenv("TG_BOT_TOKEN", "")
TG_CHAT_ID = os.getenv("TG_CHAT_ID", "")

HISTORY_FILE = os.getenv("HISTORY_FILE", "/home/sasha/powerwall/history.json")
ENERGY_FILE = os.getenv("ENERGY_FILE", "/home/sasha/powerwall/energy_stats.json")
MAX_POINTS = 17280

# Кількість послідовних невдалих опитувань (~5 сек кожне) перед відправкою сповіщення про втрату зв'язку
COMM_LOSS_STREAK_THRESHOLD = int(os.getenv("COMM_LOSS_STREAK_THRESHOLD", "6"))

RANGES_SECONDS = {
    "30m": 30 * 60,
    "2h": 2 * 60 * 60,
    "8h": 8 * 60 * 60,
    "24h": 24 * 60 * 60
}


def _create_powerwall_client():
    kwargs = {
        "host": PW_HOST,
        "password": PW_PASSWORD,
        "email": PW_EMAIL,
        "gw_pwd": PW_GW_PWD
    }
    if PW_RSA_KEY_PATH and os.path.exists(PW_RSA_KEY_PATH):
        for param_name in ("rsa_key_path", "key_path"):
            try:
                return pypowerwall.Powerwall(**kwargs, **{param_name: PW_RSA_KEY_PATH})
            except TypeError:
                continue
    return pypowerwall.Powerwall(**kwargs)


pw = _create_powerwall_client()

history_lock = threading.Lock()
energy_lock = threading.Lock()
pw_worker_started = False
pw_worker_lock = threading.Lock()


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


def set_powerwall_reserve(target_reserve):
    try:
        target = int(round(float(target_reserve)))
    except (TypeError, ValueError):
        return False, "Некоректне значення резерву"

    if target < 0 or target > 100:
        return False, "Значення резерву має бути в межах від 0 до 100%"

    try:
        if hasattr(pw, "set_reserve"):
            pw.set_reserve(target)
        elif hasattr(pw, "tedapi") and pw.tedapi and hasattr(pw.tedapi, "set_reserve"):
            pw.tedapi.set_reserve(target)
        else:
            return False, "Метод set_reserve недоступний у поточній версії pypowerwall"
        return True, f"Ліміт резерву встановлено на {target}%"
    except Exception as e:
        return False, f"Помилка встановлення резерву: {e}"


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


def _format_duration(seconds):
    sec = max(1, int(round(seconds)))
    if sec < 60:
        return f"{sec} сек"
    mins = sec // 60
    rem_sec = sec % 60
    if mins < 60:
        return f"{mins} хв {rem_sec} сек" if rem_sec else f"{mins} хв"
    hours = mins // 60
    rem_min = mins % 60
    return f"{hours} год {rem_min} хв"


def powerwall_worker():
    tick = 0
    last_grid_online = None
    offline_streak = 0
    online_streak = 0
    pw_low_bat_alerted = False
    deye_low_bat_alerted = False
    last_sample_ts = time.time()

    # Стан моніторингу зв'язку з Powerwall
    pw_comm_alerted = False
    pw_fail_streak = 0
    pw_ok_streak = 0
    pw_lost_ts = None

    # Стан моніторингу зв'язку з Deye
    deye_comm_alerted = False
    deye_fail_streak = 0
    deye_ok_streak = 0
    deye_lost_ts = None
    deye_seen_online = False

    while True:
        started_at = time.monotonic()
        try:
            level = None
            reserve = None
            power_data = {}
            grid_status = None
            v1 = v2 = v3 = None

            try:
                level = pw.level()
                if level is not None:
                    reserve = pw.get_reserve()
                    power_data = pw.power() or {}
                    grid_status = pw.grid_status()
                    v1, v2, v3, _, _, _, _, _, _ = get_phase_metrics()
            except Exception:
                level = None

            deye_snap = get_deye_snapshot()
            v_settings = load_voltage_settings()

            # --- 1. Контроль зв'язку з TESLA POWERWALL ---
            if level is None:
                pw_fail_streak += 1
                pw_ok_streak = 0
                if pw_fail_streak >= COMM_LOSS_STREAK_THRESHOLD and not pw_comm_alerted:
                    pw_comm_alerted = True
                    pw_lost_ts = time.time()
                    send_telegram(
                        f"⚠️ <b>Втрачено зв'язок із Tesla Powerwall!</b>\n"
                        f"🌐 Шлюз <code>{PW_HOST}</code> не відповідає."
                    )
            else:
                pw_ok_streak += 1
                pw_fail_streak = 0
                if pw_comm_alerted and pw_ok_streak >= 2:
                    pw_comm_alerted = False
                    downtime_str = _format_duration(time.time() - pw_lost_ts) if pw_lost_ts else "невідомо"
                    pw_lost_ts = None
                    send_telegram(
                        f"✅ <b>Зв'язок із Tesla Powerwall відновлено!</b>\n"
                        f"⏱ Час відсутності: <b>{downtime_str}</b>\n"
                        f"🔋 Заряд батареї: <b>{round(level, 1)}%</b>"
                    )

            # --- 2. Контроль зв'язку з ІНВЕРТОРОМ DEYE ---
            deye_is_online = bool(deye_snap.get("online"))
            if deye_is_online:
                deye_seen_online = True
                deye_ok_streak += 1
                deye_fail_streak = 0
                if deye_comm_alerted and deye_ok_streak >= 2:
                    deye_comm_alerted = False
                    downtime_str = _format_duration(time.time() - deye_lost_ts) if deye_lost_ts else "невідомо"
                    deye_lost_ts = None
                    send_telegram(
                        f"✅ <b>Зв'язок з інвертором Deye відновлено!</b>\n"
                        f"⏱ Час відсутності: <b>{downtime_str}</b>\n"
                        f"🔋 Заряд АКБ Deye: <b>{deye_snap.get('soc', '—')}%</b> ({deye_snap.get('bat_v', '—')} В)"
                    )
            else:
                deye_fail_streak += 1
                deye_ok_streak = 0
                # Не надсилаємо помилку в перші ~10 сек після рестарту служби, поки потік Deye робить перше опитування
                min_streak = COMM_LOSS_STREAK_THRESHOLD if deye_seen_online else max(COMM_LOSS_STREAK_THRESHOLD, 6)
                if deye_fail_streak >= min_streak and not deye_comm_alerted:
                    deye_comm_alerted = True
                    deye_lost_ts = time.time()
                    send_telegram(
                        f"⚠️ <b>Втрачено зв'язок з інвертором Deye!</b>\n"
                        f"📡 Логер Solarman не відповідає на запити."
                    )

            # Автоматизація керування за напругою фази L1
            automation.step(v1, level, reserve, v_settings)

            now_float = time.time()
            dt_sec = max(0.0, min(now_float - last_sample_ts, 30.0))
            last_sample_ts = now_float

            # --- Сповіщення про низький заряд DEYE ---
            deye_low_thresh = float(v_settings.get("deye_low_bat_pct", 20))
            if deye_is_online:
                deye_soc_val = float(deye_snap.get("soc_num", 0))
                if deye_soc_val <= deye_low_thresh and not deye_low_bat_alerted:
                    deye_low_bat_alerted = True
                    send_telegram(
                        f"🪫 <b>Низький заряд Deye: {int(round(deye_soc_val))}%</b> (поріг {int(round(deye_low_thresh))}%)\n"
                        f"⚡ Напруга АКБ Deye: <b>{deye_snap.get('bat_v', '—')} В</b>\n"
                        f"🔌 Навантаження Deye: <b>{deye_snap.get('load_w', '—')} Вт</b>"
                    )
                elif deye_soc_val >= (deye_low_thresh + 5) and deye_low_bat_alerted:
                    deye_low_bat_alerted = False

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

                deye_soc_hist = None
                deye_load_hist = None
                if deye_is_online:
                    deye_soc_hist = deye_snap.get("soc_num")
                    try:
                        deye_load_hist = round(float(deye_snap.get("load_w", 0)) / 1000.0, 2)
                    except (TypeError, ValueError):
                        deye_load_hist = None

                point = {
                    "ts": int(now_float),
                    "time": now_dt.strftime("%H:%M:%S"),
                    "level": round(level, 1),
                    "load": round(abs(load_w) / 1000, 2),
                    "site": round(site_w / 1000, 2),
                    "battery": round(bat_w / 1000, 2),
                    "v1": v1,
                    "v2": v2,
                    "v3": v3,
                    "deye_soc": deye_soc_hist,
                    "deye_load": deye_load_hist
                }

                with history_lock:
                    history_data.append(point)
                    if len(history_data) > MAX_POINTS:
                        del history_data[:-MAX_POINTS]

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

                # --- Сповіщення про низький заряд POWERWALL ---
                pw_low_thresh = float(v_settings.get("pw_low_bat_pct", 20))
                if level <= pw_low_thresh and not pw_low_bat_alerted:
                    pw_low_bat_alerted = True
                    send_telegram(
                        f"🪫 <b>Низький заряд Powerwall: {round(level, 1)}%</b> (поріг {int(round(pw_low_thresh))}%)\n"
                        f"🏠 Споживання будинку: <b>{round(abs(load_w)/1000, 2)} кВт</b>"
                    )
                elif level >= (pw_low_thresh + 5) and pw_low_bat_alerted:
                    pw_low_bat_alerted = False

        except Exception:
            pass

        elapsed = time.monotonic() - started_at
        sleep_time = max(0.5, POWERWALL_POLL_INTERVAL - elapsed)
        time.sleep(sleep_time)


def start_powerwall_worker():
    global pw_worker_started
    with pw_worker_lock:
        if pw_worker_started:
            return
        t_pw = threading.Thread(target=powerwall_worker, name="PowerwallPoller", daemon=True)
        t_pw.start()
        pw_worker_started = True


def format_kw(watts):
    if watts is None:
        return "—"
    return f"{abs(watts) / 1000:.2f}"


def get_current_snapshot(range_key="2h"):
    level = pw.level()
    reserve = pw.get_reserve()
    power_data = pw.power() or {}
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

    return {
        "pw_online": pw_online,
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
        "automation": automation.get_state(),
        "voltage_settings": load_voltage_settings(),
        "history": get_filtered_history(range_key),
        "updated_at": datetime.now().strftime("%H:%M:%S")
    }
