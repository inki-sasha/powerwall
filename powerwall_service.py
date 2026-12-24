from deye_service import get_deye_data, set_deye_grid_charge_current
import json
import os
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
import pypowerwall

PW_CAPACITY_KWH = float(os.getenv("PW_CAPACITY_KWH", "13.5"))
DEYE_CAPACITY_KWH = float(os.getenv("DEYE_CAPACITY_KWH", "16.08"))

from deye_service import DEYE_IP, get_deye_snapshot
from history_db import (
    append_history_point,
    cleanup_old_history,
    get_energy_summary,
    get_filtered_history,
    init_history_db,
    record_energy_delta
)
from voltage_automation import VoltageAutomation
from deye_automation import DeyeAutomation
from voltage_settings import get_voltage_settings

PW_HOST = os.getenv("PW_HOST", "192.168.91.1")
PW_PASSWORD = os.getenv("PW_PASSWORD", "")
PW_EMAIL = os.getenv("PW_EMAIL", "")
PW_GW_PWD = os.getenv("PW_GW_PWD", "")
PW_RSA_KEY_PATH = os.getenv("PW_RSA_KEY_PATH", "/home/sasha/powerwall/tedapi_rsa_private.pem")
POWERWALL_POLL_INTERVAL = float(os.getenv("POWERWALL_POLL_INTERVAL", "5.0"))

TG_BOT_TOKEN = os.getenv("TG_BOT_TOKEN", "")
TG_CHAT_ID = os.getenv("TG_CHAT_ID", "")
COMM_LOSS_STREAK_THRESHOLD = int(os.getenv("COMM_LOSS_STREAK_THRESHOLD", "6"))


def _create_powerwall_client():
    kwargs = {
        "host": PW_HOST,
        "password": PW_PASSWORD,
        "email": PW_EMAIL,
        "gw_pwd": PW_GW_PWD
    }
    if PW_RSA_KEY_PATH and os.path.exists(PW_RSA_KEY_PATH):
        try:
            return pypowerwall.Powerwall(**kwargs, rsa_key_path=PW_RSA_KEY_PATH)
        except TypeError:
            pass
    return pypowerwall.Powerwall(**kwargs)


pw = _create_powerwall_client()
init_history_db()

_pw_worker_started = False
_pw_worker_lock = threading.Lock()


def send_telegram(text):
    """Надсилає повідомлення у Telegram через стандартний urllib."""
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


automation = VoltageAutomation(pw, send_telegram)
deye_automation = DeyeAutomation(set_charge_fn=set_deye_grid_charge_current, notify_fn=send_telegram)


def set_powerwall_reserve(target_reserve):
    """Змінює ліміт резерву Powerwall через RSA-ключ / TEDAPI."""
    target = int(max(0, min(100, round(target_reserve))))
    if hasattr(pw, "set_reserve"):
        pw.set_reserve(target)
        return target
    if hasattr(pw, "tedapi") and pw.tedapi and hasattr(pw.tedapi, "set_reserve"):
        pw.tedapi.set_reserve(target)
        return target
    raise RuntimeError("Метод set_reserve недоступний у поточній версії pypowerwall")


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


def _fmt_duration(seconds):
    sec = max(1, int(round(seconds)))
    mins, s = divmod(sec, 60)
    hrs, m = divmod(mins, 60)
    if hrs > 0:
        return f"{hrs} год {m} хв"
    if mins > 0:
        return f"{mins} хв {s} сек"
    return f"{s} сек"


def powerwall_worker():
    """Фоновий потік опитування Powerwall, автоматизації, запису в SQLite та сповіщень Telegram."""
    tick = 0
    last_grid_online = None
    offline_streak = 0
    online_streak = 0

    pw_low_bat_alerted = False
    deye_low_bat_alerted = False

    pw_comm_lost = False
    pw_comm_fail_streak = 0
    pw_comm_ok_streak = 0
    pw_comm_lost_ts = None

    deye_ever_online = False
    deye_comm_lost = False
    deye_comm_fail_streak = 0
    deye_comm_ok_streak = 0
    deye_comm_lost_ts = None

    last_sample_ts = time.time()
    last_discharge_report_ts = 0.0

    while True:
        started_at = time.monotonic()
        try:
            level = pw.level()
            power_data = pw.power() or {}
            grid_status = pw.grid_status()
            curr_reserve = pw.get_reserve()
            v1, v2, v3, _, _, _, _, _, _ = get_phase_metrics()
            deye_snap = get_deye_snapshot()
            vs = get_voltage_settings()

            now_float = time.time()
            dt_sec = max(0.0, min(now_float - last_sample_ts, 30.0))
            last_sample_ts = now_float

            if level is not None:
                # --- КОНТРОЛЬ ЗВ'ЯЗКУ POWERWALL ---
                pw_comm_fail_streak = 0
                if pw_comm_lost:
                    pw_comm_ok_streak += 1
                    if pw_comm_ok_streak >= 2:
                        downtime = _fmt_duration(now_float - (pw_comm_lost_ts or now_float))
                        pw_comm_lost = False
                        pw_comm_ok_streak = 0
                        pw_comm_lost_ts = None
                        send_telegram(
                            f"✅ <b>Зв'язок з Tesla Powerwall відновлено!</b>\n"
                            f"⏱ Час відсутності: <b>{downtime}</b>\n"
                            f"🔋 Заряд Powerwall: <b>{round(level, 1)}%</b>"
                        )
                else:
                    pw_comm_ok_streak = 0

                # Виклик автоматизації за напругою фази L1
                automation.step(v1, level, curr_reserve, vs)
                deye_automation.step(get_deye_data(), vs)

                site_w = power_data.get("site", 0) or 0
                load_w = power_data.get("load", 0) or 0
                bat_w = power_data.get("battery", 0) or 0

                load_kwh_delta = (abs(load_w) * dt_sec) / 3600000.0
                now_dt = datetime.fromtimestamp(now_float)
                day_key = now_dt.strftime("%Y-%m-%d")
                month_key = now_dt.strftime("%Y-%m")
                record_energy_delta(day_key, month_key, load_kwh_delta)

                deye_soc_val = None
                deye_load_kw = None
                if deye_snap.get("online"):
                    try:
                        deye_soc_val = int(deye_snap.get("soc_num", 0))
                        deye_load_kw = round(float(deye_snap.get("load_w", 0)) / 1000.0, 2)
                    except (TypeError, ValueError):
                        pass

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
                    "deye_soc": deye_soc_val,
                    "deye_load": deye_load_kw
                }
                append_history_point(point)

                tick += 1
                if tick >= 720:
                    cleanup_old_history()
                    tick = 0

                # --- СПОВІЩЕННЯ ПРО ЗОВНІШНЮ МЕРЕЖУ ---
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
                            pw_eta_s = ""
                            if level is not None:
                                pw_av = max(0.0, (float(level) - 5.0) * (PW_CAPACITY_KWH / 100.0))
                                pw_dw = max((power_data.get("battery", 0) or 0) / 1000.0, abs(load_w) / 1000.0)
                                if pw_dw > 0.05:
                                    hrs = pw_av / pw_dw
                                    pw_eta_s = f" (~{int(hrs)} год {int(round((hrs - int(hrs)) * 60)):02d} хв)"
                            deye_line = ""
                            if deye_snap.get("online"):
                                d_soc = deye_snap.get("soc_num", deye_snap.get("soc", "—"))
                                d_v = deye_snap.get("battery_v", "—")
                                d_eta_s = ""
                                try:
                                    d_av = max(0.0, (float(d_soc) - 10.0) * (DEYE_CAPACITY_KWH / 100.0))
                                    d_dw = max((deye_snap.get("battery_w", 0) or 0) / 1000.0, abs(deye_snap.get("load_w", 0) or 0) / 1000.0)
                                    if d_dw > 0.05:
                                        d_hrs = d_av / d_dw
                                        d_eta_s = f" (~{int(d_hrs)} год {int(round((d_hrs - int(d_hrs)) * 60)):02d} хв)"
                                except Exception:
                                    pass
                                deye_line = f"\n🔋 Заряд Deye: <b>{d_soc}%</b> ({d_v} В){d_eta_s}"
                            deye_load_line = ""
                            if deye_snap.get("online"):
                                d_load_kw = round(abs(deye_snap.get("load_w", 0) or 0) / 1000.0, 2)
                                deye_load_line = f"\n🏠 Навантаження Deye: <b>{d_load_kw} кВт</b>"
                            send_telegram(
                                f"⚡️ <b>Зникла зовнішня мережа!</b>\n"
                                f"🔋 Заряд Powerwall: <b>{round(level, 1)}%</b>{pw_eta_s}{deye_line}\n"
                                f"🏠 Навантаження Powerwall: <b>{round(abs(load_w)/1000, 2)} кВт</b>{deye_load_line}"
                            )
                    elif is_online and not last_grid_online:
                        online_streak += 1
                        offline_streak = 0
                        if online_streak >= 2:
                            last_grid_online = True
                            online_streak = 0
                            deye_rest_line = ""
                            if deye_snap.get("online"):
                                d_soc = deye_snap.get("soc_num", deye_snap.get("soc", "—"))
                                d_v = deye_snap.get("battery_v", "—")
                                deye_rest_line = f"\n🔋 Заряд Deye: <b>{d_soc}%</b> ({d_v} В)"
                            send_telegram(
                                f"✅ <b>Зовнішню мережу відновлено!</b>\n"
                                f"🔋 Заряд Powerwall: <b>{round(level, 1)}%</b>{deye_rest_line}"
                            )
                    else:
                        offline_streak = 0
                        online_streak = 0

                # --- СПОВІЩЕННЯ ПРО НИЗЬКИЙ ЗАРЯД POWERWALL ---
                pw_low_thresh = float(vs.get("pw_low_bat_pct", 25))
                if level <= pw_low_thresh and not pw_low_bat_alerted:
                    pw_low_bat_alerted = True
                    send_telegram(
                        f"🪫 <b>Низький заряд Powerwall: {round(level, 1)}%</b> (поріг ≤ {int(pw_low_thresh)}%)\n"
                        f"🏠 Споживання будинку: <b>{round(abs(load_w)/1000, 2)} кВт</b>"
                    )
                elif level >= (pw_low_thresh + 5.0) and pw_low_bat_alerted:
                    pw_low_bat_alerted = False
            else:
                pw_comm_fail_streak += 1
                pw_comm_ok_streak = 0
                if pw_comm_fail_streak >= COMM_LOSS_STREAK_THRESHOLD and not pw_comm_lost:
                    pw_comm_lost = True
                    pw_comm_lost_ts = now_float
                    send_telegram(
                        f"⚠️ <b>Втрачено зв'язок з Tesla Powerwall!</b>\n"
                        f"🌐 Шлюз ({PW_HOST}) не відповідає на запити"
                    )

            # --- КОНТРОЛЬ ЗВ'ЯЗКУ ТА НИЗЬКОГО ЗАРЯДУ DEYE ---
            if deye_snap.get("online"):
                deye_ever_online = True
                deye_comm_fail_streak = 0
                if deye_comm_lost:
                    deye_comm_ok_streak += 1
                    if deye_comm_ok_streak >= 2:
                        downtime = _fmt_duration(now_float - (deye_comm_lost_ts or now_float))
                        deye_comm_lost = False
                        deye_comm_ok_streak = 0
                        deye_comm_lost_ts = None
                        send_telegram(
                            f"✅ <b>Зв'язок з інвертором Deye відновлено!</b>\n"
                            f"⏱ Час відсутності: <b>{downtime}</b>\n"
                            f"🔋 Заряд АКБ Deye: <b>{deye_snap.get('soc', '—')}%</b>"
                        )
                else:
                    deye_comm_ok_streak = 0

                try:
                    deye_soc = float(deye_snap.get("soc_num", 0))
                    deye_low_thresh = float(vs.get("deye_low_bat_pct", 20))
                    if deye_soc <= deye_low_thresh and not deye_low_bat_alerted:
                        deye_low_bat_alerted = True
                        send_telegram(
                            f"🪫 <b>Низький заряд Deye: {int(deye_soc)}%</b> "
                            f"({deye_snap.get('bat_v', '—')} В, поріг ≤ {int(deye_low_thresh)}%)\n"
                            f"⚡ Навантаження Deye: <b>{deye_snap.get('load_w', '—')} Вт</b>"
                        )
                    elif deye_soc >= (deye_low_thresh + 5.0) and deye_low_bat_alerted:
                        deye_low_bat_alerted = False
                except (TypeError, ValueError):
                    pass
            elif deye_ever_online:
                deye_comm_fail_streak += 1
                deye_comm_ok_streak = 0
                if deye_comm_fail_streak >= COMM_LOSS_STREAK_THRESHOLD and not deye_comm_lost:
                    deye_comm_lost = True
                    deye_comm_lost_ts = now_float
                    send_telegram(
                        f"⚠️ <b>Втрачено зв'язок з інвертором Deye!</b>\n"
                        f"🌐 Логер ({DEYE_IP}) не відповідає\n"
                        f"🔋 Останній відомий заряд АКБ Deye: <b>{deye_snap.get('soc', '—')}%</b>"
                    )

                # --- ПЕРІОДИЧНИЙ ЗВІТ ПРИ РОЗРЯДІ АКБ ---
            rep_min = int(vs.get("discharge_report_interval_min", 30) or 0)
            if rep_min > 0:
                pw_discharging = (level is not None) and ((power_data.get("battery", 0) or 0) > 50)
                deye_discharging = bool(deye_snap.get("online")) and ((deye_snap.get("battery_w", 0) or 0) > 50)
                if pw_discharging or deye_discharging:
                    if last_discharge_report_ts == 0.0:
                        last_discharge_report_ts = now_float
                    elif (now_float - last_discharge_report_ts) >= (rep_min * 60):
                        last_discharge_report_ts = now_float
                        lines = ["🔋 <b>Звіт про розряд батареї</b>"]
                        def _fmt_eta(kwh_avail, kw_draw):
                            if kw_draw <= 0.05:
                                return "∞"
                            hrs = kwh_avail / kw_draw
                            h = int(hrs)
                            m = int(round((hrs - h) * 60))
                            if m == 60:
                                h += 1
                                m = 0
                            return f"~{h} год {m:02d} хв" if h > 0 else f"~{m} хв"

                        if level is not None:
                            pw_kw = round((power_data.get("battery", 0) or 0) / 1000.0, 2)
                            pw_avail = max(0.0, (float(level) - 5.0) * (PW_CAPACITY_KWH / 100.0))
                            pw_eta = _fmt_eta(pw_avail, max(pw_kw, abs(power_data.get("load", 0) or 0) / 1000.0))
                            lines.append(f"• Powerwall: <b>{round(level, 1)}%</b> ({pw_kw:+.2f} кВт | {pw_eta})")
                        if deye_snap.get("online"):
                            d_soc = deye_snap.get("soc_num", deye_snap.get("soc", "—"))
                            d_v = deye_snap.get("battery_v", "—")
                            d_kw = round((deye_snap.get("battery_w", 0) or 0) / 1000.0, 2)
                            try:
                                d_avail = max(0.0, (float(d_soc) - 10.0) * (DEYE_CAPACITY_KWH / 100.0))
                                d_load = max(d_kw, abs(deye_snap.get("load_w", 0) or 0) / 1000.0)
                                d_eta = _fmt_eta(d_avail, d_load)
                            except Exception:
                                d_eta = "—"
                            lines.append(f"• Deye: <b>{d_soc}%</b> ({d_v} В, {d_kw:+.2f} кВт | {d_eta})")
                        send_telegram("\n".join(lines))
                else:
                    last_discharge_report_ts = 0.0

        except Exception:
            pw_comm_fail_streak += 1
            pw_comm_ok_streak = 0
            if pw_comm_fail_streak >= COMM_LOSS_STREAK_THRESHOLD and not pw_comm_lost:
                pw_comm_lost = True
                pw_comm_lost_ts = time.time()
                send_telegram(
                    f"⚠️ <b>Втрачено зв'язок з Tesla Powerwall!</b>\n"
                    f"🌐 Шлюз ({PW_HOST}) не відповідає на запити"
                )

        elapsed = time.monotonic() - started_at
        sleep_time = max(0.5, POWERWALL_POLL_INTERVAL - elapsed)
        time.sleep(sleep_time)


def start_powerwall_worker():
    """Запускає фоновий потік опитування Powerwall один раз."""
    global _pw_worker_started
    with _pw_worker_lock:
        if _pw_worker_started:
            return
        t = threading.Thread(target=powerwall_worker, name="PowerwallPoller", daemon=True)
        t.start()
        _pw_worker_started = True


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
    reserve_str = f"{round(reserve)}" if reserve is not None else "—"

    return {
        "pw_online": pw_online,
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
        "automation": automation.get_state(),
        "voltage_settings": get_voltage_settings(),
        "deye": deye_data,
        "energy": energy_data,
        "history": get_filtered_history(range_key),
        "pw_capacity_kwh": PW_CAPACITY_KWH,
        "deye_capacity_kwh": DEYE_CAPACITY_KWH,
        "updated_at": datetime.now().strftime("%H:%M:%S")
    }
