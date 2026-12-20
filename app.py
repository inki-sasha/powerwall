import json
import os
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from flask import Flask, jsonify, render_template_string, request
import pypowerwall
from pysolarmanv5 import PySolarmanV5


def load_env_file(filepath=None):
    """Завантажує змінні з .env файлу в os.environ без зовнішніх залежностей."""
    if filepath is None:
        base_dir = os.path.dirname(os.path.abspath(__file__))
        filepath = os.path.join(base_dir, ".env")
    if not os.path.exists(filepath):
        return
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip()
                if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
                    val = val[1:-1]
                elif "#" in val:
                    val = val.split("#", 1)[0].strip()
                os.environ.setdefault(key, val)
    except Exception:
        pass


load_env_file()

app = Flask(__name__)

# --- НАЛАШТУВАННЯ ПІДКЛЮЧЕННЯ POWERWALL ---
PW_HOST = os.getenv("PW_HOST", "192.168.91.1")
PW_PASSWORD = os.getenv("PW_PASSWORD", "")
PW_EMAIL = os.getenv("PW_EMAIL", "")
PW_GW_PWD = os.getenv("PW_GW_PWD", "")

pw = pypowerwall.Powerwall(
    host=PW_HOST,
    password=PW_PASSWORD,
    email=PW_EMAIL,
    gw_pwd=PW_GW_PWD
)

# --- НАЛАШТУВАННЯ ПІДКЛЮЧЕННЯ DEYE ---
DEYE_IP = os.getenv("DEYE_IP", "192.168.21.11")
DEYE_SN = int(os.getenv("DEYE_SN", "1292548576"))
DEYE_PORT = int(os.getenv("DEYE_PORT", "8899"))
DEYE_SLAVE_ID = int(os.getenv("DEYE_SLAVE_ID", "1"))
DEYE_POLL_INTERVAL = float(os.getenv("DEYE_POLL_INTERVAL", "5.0"))
POWERWALL_POLL_INTERVAL = float(os.getenv("POWERWALL_POLL_INTERVAL", "5.0"))

# --- НАЛАШТУВАННЯ TELEGRAM ---
TG_BOT_TOKEN = os.getenv("TG_BOT_TOKEN", "")
TG_CHAT_ID = os.getenv("TG_CHAT_ID", "")
LOW_BATTERY_THRESHOLD = float(os.getenv("LOW_BATTERY_THRESHOLD", "20"))
# -----------------------------

HISTORY_FILE = os.getenv("HISTORY_FILE", "/home/sasha/powerwall/history.json")
ENERGY_FILE = os.getenv("ENERGY_FILE", "/home/sasha/powerwall/energy_stats.json")
MAX_POINTS = 17280  # 24 години при інтервалі 5 секунд (24 * 3600 / 5)

history_lock = threading.Lock()
energy_lock = threading.Lock()
deye_lock = threading.Lock()
workers_started = False
workers_lock = threading.Lock()

# Кеш останнього стану Deye (оновлюється у власному фоновому потоці)
deye_state = {
    "online": False,
    "soc": "—",
    "soc_num": 0,
    "soc_raw": None,
    "bat_v": "—",
    "bat_w": "—",
    "bat_status": "Очікування даних...",
    "bat_class": "",
    "grid_v": "—",
    "grid_w": "—",
    "load_w": "—",
    "load_w_raw": None
}

# Доступні періоди відображення у секундах
RANGES_SECONDS = {
    "30m": 30 * 60,
    "2h": 2 * 60 * 60,
    "8h": 8 * 60 * 60,
    "24h": 24 * 60 * 60
}


def to_signed(val):
    return val - 65536 if val > 32767 else val


def poll_deye():
    """Безпечно зчитує показники Deye по протоколу Solarman V5 та оновлює кеш."""
    modbus = None
    try:
        modbus = PySolarmanV5(
            DEYE_IP,
            DEYE_SN,
            port=DEYE_PORT,
            mb_slave_id=DEYE_SLAVE_ID,
            socket_timeout=4,
            verbose=False
        )
        regs = modbus.read_holding_registers(register_addr=150, quantity=42)

        grid_v = round(regs[0] * 0.1, 1)
        grid_w = to_signed(regs[19])
        load_w = regs[28]
        bat_v = round(regs[33] * 0.01, 2)
        bat_soc = regs[34]
        bat_w = to_signed(regs[40])  # на Deye LP1: '-' заряд, '+' розряд

        if bat_w < -20:
            bat_status = "Заряджається"
            bat_class = "status-blue"
        elif bat_w > 20:
            bat_status = "Розряджається"
            bat_class = "status-orange"
        else:
            bat_status = "Очікування"
            bat_class = ""

        soc_clamped = max(0, min(100, int(bat_soc)))

        with deye_lock:
            deye_state.update({
                "online": True,
                "soc": f"{bat_soc}",
                "soc_num": soc_clamped,
                "soc_raw": soc_clamped,
                "bat_v": f"{bat_v:.2f}",
                "bat_w": f"{abs(bat_w)}",
                "bat_status": bat_status,
                "bat_class": bat_class,
                "grid_v": f"{grid_v:.1f}",
                "grid_w": f"{grid_w}",
                "load_w": f"{load_w}",
                "load_w_raw": int(load_w)
            })
    except Exception:
        with deye_lock:
            deye_state["online"] = False
            deye_state["soc_raw"] = None
            deye_state["load_w_raw"] = None
            deye_state["bat_status"] = "Немає зв'язку з логером"
            deye_state["bat_class"] = "status-red"
    finally:
        if modbus:
            try:
                modbus.disconnect()
            except Exception:
                pass


def get_deye_snapshot():
    with deye_lock:
        return dict(deye_state)


def send_telegram(text):
    """Надсилає повідомлення у Telegram через стандартний urllib без зайвих бібліотек."""
    if not TG_BOT_TOKEN or TG_BOT_TOKEN == "ВАШ_ТОКЕН_БОТА":
        return False, "Не вказано TG_BOT_TOKEN у файлі .env"
    if not TG_CHAT_ID or TG_CHAT_ID == "ВАШ_CHAT_ID":
        return False, "Не вказано TG_CHAT_ID у файлі .env"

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


def get_phase_metrics():
    """Отримує напругу (В), струм (А) та активну потужність (кВт) по фазах L1, L2, L3 з TESYNC (METER_X)."""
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
    """Підсвічування напруги: норма (207-253 В), відхилення або відсутність."""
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
    """Повертає 5 лічильників спожитої будинком електроенергії (кВт·год)."""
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
    """Повертає історію за обраний період із проріджуванням для швидкої роботи браузера."""
    seconds = RANGES_SECONDS.get(range_key, 7200)
    cutoff_ts = time.time() - seconds

    with history_lock:
        filtered = [
            p for p in history_data
            if p.get("ts", 0) >= cutoff_ts
        ]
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


def deye_worker():
    """Незалежний фоновий потік опитування інвертора Deye."""
    while True:
        started_at = time.monotonic()
        poll_deye()
        elapsed = time.monotonic() - started_at
        sleep_time = max(0.5, DEYE_POLL_INTERVAL - elapsed)
        time.sleep(sleep_time)


def powerwall_worker():
    """Незалежний фоновий потік опитування Powerwall, історії, лічильників та Telegram."""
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
            power_data = pw.power() or {}
            grid_status = pw.grid_status()
            v1, v2, v3, _, _, _, _, _, _ = get_phase_metrics()
            deye_snap = get_deye_snapshot()

            now_float = time.time()
            dt_sec = max(0.0, min(now_float - last_sample_ts, 30.0))
            last_sample_ts = now_float

            if level is not None:
                site_w = power_data.get("site", 0) or 0
                load_w = power_data.get("load", 0) or 0
                bat_w = power_data.get("battery", 0) or 0

                # Показники Deye для збереження в історію графіків
                deye_soc = deye_snap.get("soc_raw") if deye_snap.get("online") else None
                deye_load_w = deye_snap.get("load_w_raw") if deye_snap.get("online") else None
                deye_load_kw = round(abs(deye_load_w) / 1000, 2) if deye_load_w is not None else None

                # Інтегрування спожитої будинком електроенергії (Вт * сек -> кВт·год)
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

                now_ts = int(now_float)
                point = {
                    "ts": now_ts,
                    "time": now_dt.strftime("%H:%M:%S"),
                    "level": round(level, 1),
                    "deye_soc": deye_soc,
                    "load": round(abs(load_w) / 1000, 2),
                    "deye_load": deye_load_kw,
                    "site": round(site_w / 1000, 2),     # + імпорт, - експорт
                    "battery": round(bat_w / 1000, 2),   # + розряд, - заряд
                    "v1": v1,
                    "v2": v2,
                    "v3": v3
                }

                with history_lock:
                    history_data.append(point)
                    if len(history_data) > MAX_POINTS:
                        del history_data[0]

                tick += 1
                if tick >= 12:
                    with history_lock:
                        save_json_file(HISTORY_FILE, history_data)
                    with energy_lock:
                        save_json_file(ENERGY_FILE, energy_stats)
                    tick = 0

                # --- ЛОГІКА СПОВІЩЕНЬ TELEGRAM (POWERWALL) ---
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


def start_background_workers():
    """Запускає обидва фонові потоки один раз."""
    global workers_started
    with workers_lock:
        if workers_started:
            return
        t_deye = threading.Thread(target=deye_worker, name="DeyePoller", daemon=True)
        t_pw = threading.Thread(target=powerwall_worker, name="PowerwallPoller", daemon=True)
        t_deye.start()
        t_pw.start()
        workers_started = True


start_background_workers()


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
        site_status = "Імпорт"
        site_class = "status-orange"
    elif site_w < -20:
        site_status = "Експорт"
        site_class = "status-green"
    else:
        site_status = "Не використовується"
        site_class = ""

    pw_online = level is not None
    if grid_status is not None:
        gs_str = str(grid_status).upper()
        grid_online = ("UP" in gs_str) or ("CONNECTED" in gs_str)
    else:
        grid_online = pw_online

    level_num = round(level, 1) if level is not None else 0
    level_str = f"{level_num}" if level is not None else "—"
    reserve_str = f"{round(reserve)}" if reserve is not None else "—"

    return {
        "pw_online": pw_online,
        "grid_online": grid_online,
        "level": level_str,
        "level_num": level_num,
        "reserve": reserve_str,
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


HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="uk">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Tesla Powerwall & Deye — Моніторинг</title>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <style>
        * {
            box-sizing: border-box;
        }
        body {
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            background-color: #121212;
            color: #ffffff;
            margin: 0;
            padding: 20px;
            display: flex;
            justify-content: center;
        }
        .dashboard {
            width: 100%;
            max-width: 1260px;
        }
        h1 {
            font-size: 22px;
            font-weight: 600;
            margin-top: 0;
            margin-bottom: 18px;
            text-align: center;
            color: #e0e0e0;
        }
        .layout-columns {
            display: grid;
            grid-template-columns: minmax(340px, 450px) 1fr;
            gap: 18px;
            align-items: stretch;
        }
        .col-left, .col-right {
            min-width: 0;
            display: flex;
            flex-direction: column;
        }
        @media (max-width: 900px) {
            .layout-columns {
                grid-template-columns: 1fr;
            }
            .dashboard {
                max-width: 600px;
            }
        }
        .card {
            background-color: #1e1e1e;
            border-radius: 14px;
            padding: 16px 18px;
            margin-bottom: 14px;
            box-shadow: 0 4px 12px rgba(0, 0, 0, 0.3);
        }
        .col-left > .card:last-child,
        .col-right > .card:last-child {
            margin-bottom: 0;
        }
        .card-grow {
            flex: 1;
            display: flex;
            flex-direction: column;
        }
        /* Уніфіковані картки систем (Powerwall та Deye) */
        .sys-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 8px;
        }
        .sys-header .label {
            margin-bottom: 0;
        }
        .sys-badge {
            font-size: 11px;
            font-weight: 600;
            padding: 2px 8px;
            border-radius: 10px;
            background-color: #1f2b21;
            color: #4caf50;
            border: 1px solid #2e7d32;
        }
        .sys-badge.offline {
            background-color: #3b1818;
            color: #ef5350;
            border-color: #c62828;
        }
        .sys-soc-row {
            display: flex;
            align-items: baseline;
            justify-content: space-between;
        }
        .sys-metrics-grid {
            display: grid;
            grid-template-columns: repeat(3, 1fr);
            gap: 8px;
            margin-top: 12px;
        }
        .sys-box {
            background-color: #252525;
            border-radius: 10px;
            padding: 9px 6px;
            text-align: center;
        }
        .sys-box-title {
            font-size: 10px;
            color: #9e9e9e;
            text-transform: uppercase;
            font-weight: 600;
            margin-bottom: 4px;
        }
        .sys-box-val {
            font-size: 15px;
            font-weight: 700;
            color: #ffffff;
        }
        .sys-box-sub {
            font-size: 11px;
            color: #b0b0b0;
            margin-top: 2px;
        }
        /* Сітка фаз */
        .phases-grid {
            display: grid;
            grid-template-columns: repeat(3, 1fr);
            gap: 10px;
            margin-top: 8px;
        }
        .phase-box {
            background-color: #252525;
            border-radius: 10px;
            padding: 10px 8px;
            text-align: center;
        }
        .phase-name {
            font-size: 11px;
            color: #9e9e9e;
            margin-bottom: 4px;
            font-weight: 600;
        }
        .phase-val {
            font-size: 19px;
            font-weight: 700;
            color: #ffffff;
        }
        .phase-amp {
            font-size: 13px;
            font-weight: 600;
            color: #64b5f6;
            margin-top: 4px;
        }
        .phase-pwr {
            font-size: 13px;
            font-weight: 600;
            color: #ffb74d;
            margin-top: 3px;
            padding-top: 4px;
            border-top: 1px solid #333;
        }
        /* Сітка 5 лічильників споживання (2 зверху + 3 знизу) */
        .energy-top-grid {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 8px;
            margin-top: 8px;
            margin-bottom: 8px;
        }
        .energy-bottom-grid {
            display: grid;
            grid-template-columns: repeat(3, 1fr);
            gap: 8px;
        }
        .energy-box {
            background-color: #252525;
            border-radius: 10px;
            padding: 9px 8px;
            text-align: center;
        }
        .energy-box.highlight {
            border: 1px solid #2e7d32;
            background-color: #1f2b21;
        }
        .energy-title {
            font-size: 11px;
            color: #9e9e9e;
            font-weight: 600;
            margin-bottom: 2px;
        }
        .energy-sub {
            font-size: 10px;
            color: #757575;
            margin-bottom: 4px;
        }
        .energy-val {
            font-size: 16px;
            font-weight: 700;
            color: #ffffff;
        }
        .energy-unit {
            font-size: 11px;
            font-weight: 500;
            color: #b0b0b0;
        }
        .label {
            font-size: 12px;
            text-transform: uppercase;
            letter-spacing: 0.8px;
            color: #9e9e9e;
            margin-bottom: 6px;
        }
        .value {
            font-size: 28px;
            font-weight: 700;
            color: #ffffff;
        }
        .sub-status {
            font-size: 13px;
            margin-top: 4px;
            color: #b0b0b0;
        }
        .status-green { color: #4caf50; }
        .status-orange { color: #ff9800; }
        .status-blue { color: #42a5f5; }
        .status-red { color: #ef5350; }
        .progress-bar {
            width: 100%;
            height: 10px;
            background-color: #333;
            border-radius: 5px;
            margin-top: 10px;
            overflow: hidden;
        }
        .progress-fill {
            height: 100%;
            background-color: #4caf50;
            transition: width 0.5s ease;
        }
        .progress-fill.deye-fill {
            background-color: #42a5f5;
        }
        .range-switcher {
            display: flex;
            gap: 8px;
            margin-bottom: 14px;
            background-color: #1e1e1e;
            padding: 6px;
            border-radius: 12px;
        }
        .range-btn {
            flex: 1;
            padding: 8px 0;
            background: transparent;
            border: none;
            color: #9e9e9e;
            border-radius: 8px;
            font-size: 13px;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.2s;
        }
        .range-btn:hover {
            color: #ffffff;
            background-color: #2a2a2a;
        }
        .range-btn.active {
            background-color: #2e7d32;
            color: #ffffff;
        }
        .chart-container-soc {
            position: relative;
            height: 185px;
            width: 100%;
            margin-top: 6px;
        }
        .chart-container-power {
            position: relative;
            flex: 1;
            min-height: 220px;
            width: 100%;
            margin-top: 6px;
        }
        .chart-container-voltage {
            position: relative;
            height: 185px;
            width: 100%;
            margin-top: 6px;
        }
        .error {
            background-color: #3b1818;
            border: 1px solid #d32f2f;
            color: #ffcdd2;
            padding: 16px;
            border-radius: 12px;
            font-size: 14px;
            line-height: 1.5;
            margin-bottom: 16px;
        }
        .hidden {
            display: none;
        }
        .footer {
            text-align: center;
            font-size: 12px;
            color: #666;
            margin-top: 16px;
        }
        .live-dot {
            display: inline-block;
            width: 8px;
            height: 8px;
            background-color: #4caf50;
            border-radius: 50%;
            margin-right: 6px;
            vertical-align: middle;
        }
        .live-dot.offline {
            background-color: #d32f2f;
        }
    </style>
</head>
<body>
    <div class="dashboard">
        <h1>Tesla Powerwall & Deye</h1>

        <div id="errorBox" class="error {{ '' if error else 'hidden' }}">
            <strong>Помилка отримання даних:</strong><br>
            <span id="errorText">{{ error or '' }}</span>
        </div>

        <div id="mainContent" class="layout-columns {{ 'hidden' if error else '' }}">
            <!-- ЛІВА КОЛОНКА: Фази, Powerwall, Deye та лічильники споживання -->
            <div class="col-left">
                <!-- Напруга, струм та потужність по трьох фазах шлюзу -->
                <div class="card">
                    <div class="label">Мережа по фазах (напруга / струм / потужність)</div>
                    <div class="phases-grid">
                        <div class="phase-box">
                            <div class="phase-name">ФАЗА L1</div>
                            <div class="phase-val {{ data.v_l1_class }}" id="vL1Val">{{ data.v_l1 }} В</div>
                            <div class="phase-amp" id="iL1Val">{{ data.i_l1 }} А</div>
                            <div class="phase-pwr" id="pL1Val">{{ data.p_l1 }} кВт</div>
                        </div>
                        <div class="phase-box">
                            <div class="phase-name">ФАЗА L2</div>
                            <div class="phase-val {{ data.v_l2_class }}" id="vL2Val">{{ data.v_l2 }} В</div>
                            <div class="phase-amp" id="iL2Val">{{ data.i_l2 }} А</div>
                            <div class="phase-pwr" id="pL2Val">{{ data.p_l2 }} кВт</div>
                        </div>
                        <div class="phase-box">
                            <div class="phase-name">ФАЗА L3</div>
                            <div class="phase-val {{ data.v_l3_class }}" id="vL3Val">{{ data.v_l3 }} В</div>
                            <div class="phase-amp" id="iL3Val">{{ data.i_l3 }} А</div>
                            <div class="phase-pwr" id="pL3Val">{{ data.p_l3 }} кВт</div>
                        </div>
                    </div>
                </div>

                <!-- Картка Tesla Powerwall -->
                <div class="card">
                    <div class="sys-header">
                        <div class="label">Tesla Powerwall</div>
                        <span class="sys-badge {{ '' if data.pw_online else 'offline' }}" id="pwBadge">
                            {{ 'Онлайн' if data.pw_online else 'Офлайн' }}
                        </span>
                    </div>
                    <div class="sys-soc-row">
                        <div class="value" id="levelVal">{{ data.level }}%</div>
                        <div class="sub-status" id="reserveVal">Резерв: {{ data.reserve }}%</div>
                    </div>
                    <div class="progress-bar">
                        <div class="progress-fill" id="levelBar" style="width: {{ data.level_num }}%;"></div>
                    </div>
                    <div class="sys-metrics-grid">
                        <div class="sys-box">
                            <div class="sys-box-title">АКБ Powerwall</div>
                            <div class="sys-box-val" id="batVal">{{ data.bat_kw }} кВт</div>
                            <div class="sys-box-sub {{ data.bat_class }}" id="batStatus">{{ data.bat_status }}</div>
                        </div>
                        <div class="sys-box">
                            <div class="sys-box-title">Мережа</div>
                            <div class="sys-box-val" id="siteVal">{{ data.site_kw }} кВт</div>
                            <div class="sys-box-sub {{ data.site_class }}" id="siteStatus">{{ data.site_status }}</div>
                        </div>
                        <div class="sys-box">
                            <div class="sys-box-title">Будинок</div>
                            <div class="sys-box-val" id="loadVal">{{ data.load_kw }} кВт</div>
                            <div class="sys-box-sub">Споживання</div>
                        </div>
                    </div>
                </div>

                <!-- Картка інвертора Deye -->
                <div class="card">
                    <div class="sys-header">
                        <div class="label">Інвертор Deye</div>
                        <span class="sys-badge {{ '' if data.deye.online else 'offline' }}" id="deyeBadge">
                            {{ 'Онлайн' if data.deye.online else 'Офлайн' }}
                        </span>
                    </div>
                    <div class="sys-soc-row">
                        <div class="value" id="deyeSocVal">{{ data.deye.soc }}%</div>
                        <div class="sub-status" id="deyeBatVVal">{{ data.deye.bat_v }} В</div>
                    </div>
                    <div class="progress-bar">
                        <div class="progress-fill deye-fill" id="deyeSocBar" style="width: {{ data.deye.soc_num }}%;"></div>
                    </div>
                    <div class="sys-metrics-grid">
                        <div class="sys-box">
                            <div class="sys-box-title">АКБ Deye</div>
                            <div class="sys-box-val" id="deyeBatWVal">{{ data.deye.bat_w }} Вт</div>
                            <div class="sys-box-sub {{ data.deye.bat_class }}" id="deyeBatStatus">{{ data.deye.bat_status }}</div>
                        </div>
                        <div class="sys-box">
                            <div class="sys-box-title">Мережа вхід</div>
                            <div class="sys-box-val" id="deyeGridVVal">{{ data.deye.grid_v }} В</div>
                            <div class="sys-box-sub" id="deyeGridWVal">{{ data.deye.grid_w }} Вт</div>
                        </div>
                        <div class="sys-box">
                            <div class="sys-box-title">Навантаження</div>
                            <div class="sys-box-val" id="deyeLoadWVal">{{ data.deye.load_w }} Вт</div>
                            <div class="sys-box-sub">Вихід Deye</div>
                        </div>
                    </div>
                </div>

                <!-- 5 лічильників спожитої електроенергії (кВт·год) -->
                <div class="card card-grow">
                    <div class="label">Спожито електроенергії будинком (кВт·год)</div>
                    <div class="energy-top-grid">
                        <div class="energy-box">
                            <div class="energy-title">Попередній місяць</div>
                            <div class="energy-sub" id="prevMonthLbl">{{ data.energy.prev_month_label }}</div>
                            <div class="energy-val"><span id="prevMonthVal">{{ data.energy.prev_month_kwh }}</span> <span class="energy-unit">кВт·год</span></div>
                        </div>
                        <div class="energy-box">
                            <div class="energy-title">Поточний місяць</div>
                            <div class="energy-sub" id="currMonthLbl">{{ data.energy.curr_month_label }}</div>
                            <div class="energy-val"><span id="currMonthVal">{{ data.energy.curr_month_kwh }}</span> <span class="energy-unit">кВт·год</span></div>
                        </div>
                    </div>
                    <div class="energy-bottom-grid">
                        <div class="energy-box">
                            <div class="energy-title">Позавчора</div>
                            <div class="energy-sub" id="dayBeforeLbl">{{ data.energy.day_before_label }}</div>
                            <div class="energy-val"><span id="dayBeforeVal">{{ data.energy.day_before_kwh }}</span> <span class="energy-unit">кВт·год</span></div>
                        </div>
                        <div class="energy-box">
                            <div class="energy-title">Вчора</div>
                            <div class="energy-sub" id="yesterdayLbl">{{ data.energy.yesterday_label }}</div>
                            <div class="energy-val"><span id="yesterdayVal">{{ data.energy.yesterday_kwh }}</span> <span class="energy-unit">кВт·год</span></div>
                        </div>
                        <div class="energy-box highlight">
                            <div class="energy-title">Поточна доба</div>
                            <div class="energy-sub" id="todayLbl">{{ data.energy.today_label }}</div>
                            <div class="energy-val"><span id="todayVal">{{ data.energy.today_kwh }}</span> <span class="energy-unit">кВт·год</span></div>
                        </div>
                    </div>
                </div>
            </div>

            <!-- ПРАВА КОЛОНКА: Перемикач діапазону та всі графіки -->
            <div class="col-right">
                <div class="range-switcher">
                    <button type="button" class="range-btn" data-range="30m" onclick="setRange('30m')">30 хв</button>
                    <button type="button" class="range-btn active" data-range="2h" onclick="setRange('2h')">2 год</button>
                    <button type="button" class="range-btn" data-range="8h" onclick="setRange('8h')">8 год</button>
                    <button type="button" class="range-btn" data-range="24h" onclick="setRange('24h')">24 год</button>
                </div>

                <div class="card">
                    <div class="label">Історія заряду батарей (%)</div>
                    <div class="chart-container-soc">
                        <canvas id="socChart"></canvas>
                    </div>
                </div>

                <div class="card card-grow">
                    <div class="label">Потужність (кВт)</div>
                    <div class="chart-container-power">
                        <canvas id="powerChart"></canvas>
                    </div>
                </div>

                <div class="card">
                    <div class="label">Напруга по фазах (В)</div>
                    <div class="chart-container-voltage">
                        <canvas id="voltageChart"></canvas>
                    </div>
                </div>
            </div>
        </div>

        <div class="footer">
            <span id="liveDot" class="live-dot"></span>
            <span id="syncStatus">Живе оновлення кожні 5 сек. • Оновлено о {{ data.updated_at }}</span>
        </div>
    </div>

    <script>
        const initialHistory = {{ history_json | safe }};
        let currentRange = '2h';

        const commonOptions = {
            responsive: true,
            maintainAspectRatio: false,
            animation: { duration: 350 },
            interaction: { mode: 'index', intersect: false },
            plugins: {
                legend: { labels: { color: '#ccc', boxWidth: 12, font: { size: 11 } } }
            },
            scales: {
                x: {
                    ticks: { color: '#888', maxTicksLimit: 8, font: { size: 10 } },
                    grid: { color: '#2a2a2a' }
                }
            }
        };

        const socChart = new Chart(document.getElementById('socChart'), {
            type: 'line',
            data: {
                labels: initialHistory.map(i => i.time),
                datasets: [
                    {
                        label: 'Powerwall (%)',
                        data: initialHistory.map(i => i.level),
                        borderColor: '#4caf50',
                        backgroundColor: 'rgba(76, 175, 80, 0.15)',
                        borderWidth: 2,
                        fill: true,
                        pointRadius: 0,
                        tension: 0.2
                    },
                    {
                        label: 'Deye (%)',
                        data: initialHistory.map(i => i.deye_soc !== undefined ? i.deye_soc : null),
                        borderColor: '#42a5f5',
                        borderWidth: 2,
                        fill: false,
                        pointRadius: 0,
                        tension: 0.2,
                        spanGaps: true
                    }
                ]
            },
            options: {
                ...commonOptions,
                scales: {
                    ...commonOptions.scales,
                    y: {
                        min: 0,
                        max: 100,
                        ticks: { color: '#888', font: { size: 10 } },
                        grid: { color: '#2a2a2a' }
                    }
                }
            }
        });

        const powerChart = new Chart(document.getElementById('powerChart'), {
            type: 'line',
            data: {
                labels: initialHistory.map(i => i.time),
                datasets: [
                    {
                        label: 'Будинок',
                        data: initialHistory.map(i => i.load),
                        borderColor: '#ffffff',
                        borderWidth: 1.5,
                        pointRadius: 0,
                        tension: 0.2
                    },
                    {
                        label: 'Deye навант.',
                        data: initialHistory.map(i => i.deye_load !== undefined ? i.deye_load : null),
                        borderColor: '#ab47bc',
                        borderWidth: 1.5,
                        pointRadius: 0,
                        tension: 0.2,
                        spanGaps: true
                    },
                    {
                        label: 'Мережа',
                        data: initialHistory.map(i => i.site),
                        borderColor: '#ff9800',
                        borderWidth: 1.5,
                        pointRadius: 0,
                        tension: 0.2
                    },
                    {
                        label: 'Батарея PW',
                        data: initialHistory.map(i => i.battery),
                        borderColor: '#42a5f5',
                        borderWidth: 1.5,
                        pointRadius: 0,
                        tension: 0.2
                    }
                ]
            },
            options: {
                ...commonOptions,
                scales: {
                    ...commonOptions.scales,
                    y: {
                        ticks: { color: '#888', font: { size: 10 } },
                        grid: { color: '#2a2a2a' }
                    }
                }
            }
        });

        const voltageChart = new Chart(document.getElementById('voltageChart'), {
            type: 'line',
            data: {
                labels: initialHistory.map(i => i.time),
                datasets: [
                    {
                        label: 'L1',
                        data: initialHistory.map(i => i.v1 !== undefined ? i.v1 : null),
                        borderColor: '#ef5350',
                        borderWidth: 1.5,
                        pointRadius: 0,
                        tension: 0.2,
                        spanGaps: true
                    },
                    {
                        label: 'L2',
                        data: initialHistory.map(i => i.v2 !== undefined ? i.v2 : null),
                        borderColor: '#4caf50',
                        borderWidth: 1.5,
                        pointRadius: 0,
                        tension: 0.2,
                        spanGaps: true
                    },
                    {
                        label: 'L3',
                        data: initialHistory.map(i => i.v3 !== undefined ? i.v3 : null),
                        borderColor: '#42a5f5',
                        borderWidth: 1.5,
                        pointRadius: 0,
                        tension: 0.2,
                        spanGaps: true
                    }
                ]
            },
            options: {
                ...commonOptions,
                scales: {
                    ...commonOptions.scales,
                    y: {
                        suggestedMin: 180,
                        suggestedMax: 250,
                        ticks: { color: '#888', font: { size: 10 } },
                        grid: { color: '#2a2a2a' }
                    }
                }
            }
        });

        function setRange(rangeKey) {
            currentRange = rangeKey;
            document.querySelectorAll('.range-btn').forEach(btn => {
                btn.classList.toggle('active', btn.dataset.range === rangeKey);
            });
            fetchDashboardData();
        }

        let isFetching = false;

        async function fetchDashboardData() {
            if (isFetching) return;
            isFetching = true;

            try {
                const response = await fetch('/api/data?range=' + encodeURIComponent(currentRange), {
                    cache: 'no-store'
                });
                const payload = await response.json();

                if (!response.ok || payload.error) {
                    throw new Error(payload.error || 'Помилка відповіді сервера');
                }

                document.getElementById('errorBox').classList.add('hidden');
                document.getElementById('mainContent').classList.remove('hidden');
                document.getElementById('liveDot').classList.remove('offline');

                // Оновлення картки Powerwall
                const pwBadge = document.getElementById('pwBadge');
                pwBadge.textContent = payload.pw_online ? 'Онлайн' : 'Офлайн';
                pwBadge.className = 'sys-badge' + (payload.pw_online ? '' : ' offline');

                document.getElementById('levelVal').textContent = payload.level + '%';
                document.getElementById('reserveVal').textContent = 'Резерв: ' + payload.reserve + '%';
                document.getElementById('levelBar').style.width = payload.level_num + '%';

                document.getElementById('batVal').textContent = payload.bat_kw + ' кВт';
                const batStatusEl = document.getElementById('batStatus');
                batStatusEl.textContent = payload.bat_status;
                batStatusEl.className = 'sys-box-sub ' + payload.bat_class;

                document.getElementById('siteVal').textContent = payload.site_kw + ' кВт';
                const siteStatusEl = document.getElementById('siteStatus');
                siteStatusEl.textContent = payload.site_status;
                siteStatusEl.className = 'sys-box-sub ' + payload.site_class;

                document.getElementById('loadVal').textContent = payload.load_kw + ' кВт';

                // Оновлення картки Deye
                if (payload.deye) {
                    const deyeBadge = document.getElementById('deyeBadge');
                    deyeBadge.textContent = payload.deye.online ? 'Онлайн' : 'Офлайн';
                    deyeBadge.className = 'sys-badge' + (payload.deye.online ? '' : ' offline');

                    document.getElementById('deyeSocVal').textContent = payload.deye.soc + '%';
                    document.getElementById('deyeBatVVal').textContent = payload.deye.bat_v + ' В';
                    document.getElementById('deyeSocBar').style.width = payload.deye.soc_num + '%';

                    document.getElementById('deyeBatWVal').textContent = payload.deye.bat_w + ' Вт';
                    const deyeBatStatusEl = document.getElementById('deyeBatStatus');
                    deyeBatStatusEl.textContent = payload.deye.bat_status;
                    deyeBatStatusEl.className = 'sys-box-sub ' + payload.deye.bat_class;

                    document.getElementById('deyeGridVVal').textContent = payload.deye.grid_v + ' В';
                    document.getElementById('deyeGridWVal').textContent = payload.deye.grid_w + ' Вт';
                    document.getElementById('deyeLoadWVal').textContent = payload.deye.load_w + ' Вт';
                }

                const vL1El = document.getElementById('vL1Val');
                vL1El.textContent = payload.v_l1 + ' В';
                vL1El.className = 'phase-val ' + payload.v_l1_class;

                const vL2El = document.getElementById('vL2Val');
                vL2El.textContent = payload.v_l2 + ' В';
                vL2El.className = 'phase-val ' + payload.v_l2_class;

                const vL3El = document.getElementById('vL3Val');
                vL3El.textContent = payload.v_l3 + ' В';
                vL3El.className = 'phase-val ' + payload.v_l3_class;

                document.getElementById('iL1Val').textContent = payload.i_l1 + ' А';
                document.getElementById('iL2Val').textContent = payload.i_l2 + ' А';
                document.getElementById('iL3Val').textContent = payload.i_l3 + ' А';

                document.getElementById('pL1Val').textContent = payload.p_l1 + ' кВт';
                document.getElementById('pL2Val').textContent = payload.p_l2 + ' кВт';
                document.getElementById('pL3Val').textContent = payload.p_l3 + ' кВт';

                if (payload.energy) {
                    document.getElementById('prevMonthLbl').textContent = payload.energy.prev_month_label;
                    document.getElementById('prevMonthVal').textContent = payload.energy.prev_month_kwh;
                    document.getElementById('currMonthLbl').textContent = payload.energy.curr_month_label;
                    document.getElementById('currMonthVal').textContent = payload.energy.curr_month_kwh;
                    document.getElementById('dayBeforeLbl').textContent = payload.energy.day_before_label;
                    document.getElementById('dayBeforeVal').textContent = payload.energy.day_before_kwh;
                    document.getElementById('yesterdayLbl').textContent = payload.energy.yesterday_label;
                    document.getElementById('yesterdayVal').textContent = payload.energy.yesterday_kwh;
                    document.getElementById('todayLbl').textContent = payload.energy.today_label;
                    document.getElementById('todayVal').textContent = payload.energy.today_kwh;
                }

                document.getElementById('syncStatus').textContent =
                    'Живе оновлення кожні 5 сек. • Оновлено о ' + payload.updated_at;

                const hist = payload.history || [];
                const labels = hist.map(i => i.time);

                socChart.data.labels = labels;
                socChart.data.datasets[0].data = hist.map(i => i.level);
                socChart.data.datasets[1].data = hist.map(i => i.deye_soc !== undefined ? i.deye_soc : null);
                socChart.update('none');

                powerChart.data.labels = labels;
                powerChart.data.datasets[0].data = hist.map(i => i.load);
                powerChart.data.datasets[1].data = hist.map(i => i.deye_load !== undefined ? i.deye_load : null);
                powerChart.data.datasets[2].data = hist.map(i => i.site);
                powerChart.data.datasets[3].data = hist.map(i => i.battery);
                powerChart.update('none');

                voltageChart.data.labels = labels;
                voltageChart.data.datasets[0].data = hist.map(i => i.v1 !== undefined ? i.v1 : null);
                voltageChart.data.datasets[1].data = hist.map(i => i.v2 !== undefined ? i.v2 : null);
                voltageChart.data.datasets[2].data = hist.map(i => i.v3 !== undefined ? i.v3 : null);
                voltageChart.update('none');
            } catch (err) {
                document.getElementById('liveDot').classList.add('offline');
                document.getElementById('errorText').textContent = err.message;
                document.getElementById('errorBox').classList.remove('hidden');
            } finally {
                isFetching = false;
            }
        }

        setInterval(fetchDashboardData, 5000);
    </script>
</body>
</html>
"""


@app.route("/")
def index():
    try:
        snapshot = get_current_snapshot("2h")
        return render_template_string(
            HTML_TEMPLATE,
            data=snapshot,
            history_json=json.dumps(snapshot["history"]),
            error=None
        )
    except Exception as e:
        empty_data = {
            "pw_online": False,
            "grid_online": False,
            "level": "—",
            "level_num": 0,
            "reserve": "—",
            "load_kw": "—",
            "bat_kw": "—",
            "bat_status": "",
            "bat_class": "",
            "site_kw": "—",
            "site_status": "",
            "site_class": "",
            "v_l1": "—",
            "v_l2": "—",
            "v_l3": "—",
            "v_l1_class": "",
            "v_l2_class": "",
            "v_l3_class": "",
            "i_l1": "—",
            "i_l2": "—",
            "i_l3": "—",
            "p_l1": "—",
            "p_l2": "—",
            "p_l3": "—",
            "deye": get_deye_snapshot(),
            "energy": {
                "prev_month_label": "—",
                "prev_month_kwh": "0.00",
                "curr_month_label": "—",
                "curr_month_kwh": "0.00",
                "day_before_label": "—",
                "day_before_kwh": "0.00",
                "yesterday_label": "—",
                "yesterday_kwh": "0.00",
                "today_label": "—",
                "today_kwh": "0.00"
            },
            "updated_at": datetime.now().strftime("%H:%M:%S")
        }
        return render_template_string(
            HTML_TEMPLATE,
            data=empty_data,
            history_json="[]",
            error=str(e)
        )


@app.route("/api/data")
def api_data():
    range_key = request.args.get("range", "2h")
    if range_key not in RANGES_SECONDS:
        range_key = "2h"
    try:
        return jsonify(get_current_snapshot(range_key))
    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
