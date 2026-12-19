import json
import os
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from flask import Flask, jsonify, render_template_string, request
import pypowerwall

app = Flask(__name__)

# --- НАЛАШТУВАННЯ ПІДКЛЮЧЕННЯ POWERWALL ---
pw = pypowerwall.Powerwall(
    host="192.168.91.1",
    password="",
    email="",
    gw_pwd="HLBYDSHMDA"
)

# --- НАЛАШТУВАННЯ TELEGRAM ---                                     t.me/zmr_cnap_tesla_user_bot
TG_BOT_TOKEN = "9038383214:AAEugtQ78uSilIcQ7X7YniCQPhV4TtcDbEs"   # Отримайте у @BotFather
TG_CHAT_ID = "5122455332"                                         # Отримайте у @userinfobot або @getmyid_bot
LOW_BATTERY_THRESHOLD = 25                                        # Поріг сповіщення про низький заряд (%)
# -----------------------------

HISTORY_FILE = "/home/sasha/powerwall/history.json"
MAX_POINTS = 17280  # 24 години при інтервалі 5 секунд (24 * 3600 / 5)
history_lock = threading.Lock()

# Доступні періоди відображення у секундах
RANGES_SECONDS = {
    "15m": 15 * 60,
    "1h": 60 * 60,
    "6h": 6 * 60 * 60,
    "24h": 24 * 60 * 60
}


def send_telegram(text):
    """Надсилає повідомлення у Telegram через стандартний urllib без зайвих бібліотек."""
    if not TG_BOT_TOKEN or TG_BOT_TOKEN == "ВАШ_ТОКЕН_БОТА":
        return False, "Не вказано TG_BOT_TOKEN у файлі app.py"
    if not TG_CHAT_ID or TG_CHAT_ID == "ВАШ_CHAT_ID":
        return False, "Не вказано TG_CHAT_ID у файлі app.py"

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


def load_history():
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data[-MAX_POINTS:] if isinstance(data, list) else []
        except Exception:
            return []
    return []


def save_history(data):
    try:
        tmp_file = HISTORY_FILE + ".tmp"
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":"))
        os.replace(tmp_file, HISTORY_FILE)
    except Exception:
        pass


history_data = load_history()


def get_filtered_history(range_key="1h"):
    """Повертає історію за обраний період із проріджуванням для швидкої роботи браузера."""
    seconds = RANGES_SECONDS.get(range_key, 3600)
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


def background_collector():
    """Фоновий потік: збирає дані кожні 5 сек (включно з напругою фаз) і відстежує події для Telegram."""
    tick = 0
    last_grid_online = None
    offline_streak = 0
    online_streak = 0
    low_bat_alerted = False

    while True:
        try:
            level = pw.level()
            power_data = pw.power() or {}
            grid_status = pw.grid_status()
            v1, v2, v3, _, _, _, _, _, _ = get_phase_metrics()

            if level is not None:
                site_w = power_data.get("site", 0) or 0
                load_w = power_data.get("load", 0) or 0
                bat_w = power_data.get("battery", 0) or 0

                now_ts = int(time.time())
                point = {
                    "ts": now_ts,
                    "time": datetime.fromtimestamp(now_ts).strftime("%H:%M:%S"),
                    "level": round(level, 1),
                    "load": round(abs(load_w) / 1000, 2),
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
                        save_history(history_data)
                        tick = 0

                # --- ЛОГІКА СПОВІЩЕНЬ TELEGRAM ---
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

        time.sleep(5)


collector_thread = threading.Thread(target=background_collector, daemon=True)
collector_thread.start()


def format_kw(watts):
    if watts is None:
        return "—"
    return f"{abs(watts) / 1000:.2f}"


def get_current_snapshot(range_key="1h"):
    level = pw.level()
    reserve = pw.get_reserve()
    power_data = pw.power() or {}
    v1, v2, v3, i1, i2, i3, p1, p2, p3 = get_phase_metrics()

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

    level_num = round(level, 1) if level is not None else 0
    level_str = f"{level_num}" if level is not None else "—"
    reserve_str = f"{round(reserve)}" if reserve is not None else "—"

    return {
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
        "history": get_filtered_history(range_key),
        "updated_at": datetime.now().strftime("%H:%M:%S")
    }


HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="uk">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Tesla Powerwall — Моніторинг</title>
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
            max-width: 1200px;
        }
        h1 {
            font-size: 22px;
            font-weight: 600;
            margin-top: 0;
            margin-bottom: 20px;
            text-align: center;
            color: #e0e0e0;
        }
        .layout-columns {
            display: grid;
            grid-template-columns: minmax(340px, 460px) 1fr;
            gap: 20px;
            align-items: start;
        }
        .col-left, .col-right {
            min-width: 0;
        }
        @media (max-width: 860px) {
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
            padding: 20px;
            margin-bottom: 16px;
            box-shadow: 0 4px 12px rgba(0, 0, 0, 0.3);
        }
        .col-left > .card:last-child,
        .col-right > .card:last-child {
            margin-bottom: 0;
        }
        .grid {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 12px;
            margin-bottom: 16px;
        }
        .grid .card {
            margin-bottom: 0;
            padding: 16px;
        }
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
        .value.small {
            font-size: 22px;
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
            margin-top: 12px;
            overflow: hidden;
        }
        .progress-fill {
            height: 100%;
            background-color: #4caf50;
            transition: width 0.5s ease;
        }
        .range-switcher {
            display: flex;
            gap: 8px;
            margin-bottom: 16px;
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
        .chart-container {
            position: relative;
            height: 315px;
            width: 100%;
            margin-top: 10px;
        }
        .chart-container-small {
            position: relative;
            height: 185px;
            width: 100%;
            margin-top: 8px;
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
            margin-top: 20px;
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
        .btn {
            display: inline-block;
            margin-top: 10px;
            padding: 8px 16px;
            background: #2c2c2c;
            color: #fff;
            border: none;
            border-radius: 8px;
            font-size: 13px;
            cursor: pointer;
        }
        .btn:hover {
            background: #383838;
        }
    </style>
</head>
<body>
    <div class="dashboard">
        <h1>Tesla Powerwall</h1>

        <div id="errorBox" class="error {{ '' if error else 'hidden' }}">
            <strong>Помилка отримання даних:</strong><br>
            <span id="errorText">{{ error or '' }}</span>
        </div>

        <div id="mainContent" class="layout-columns {{ 'hidden' if error else '' }}">
            <!-- ЛІВА КОЛОНКА: показники, фази та графік напруги по фазах -->
            <div class="col-left">
                <div class="card">
                    <div class="label">Рівень заряду</div>
                    <div class="value" id="levelVal">{{ data.level }}%</div>
                    <div class="progress-bar">
                        <div class="progress-fill" id="levelBar" style="width: {{ data.level_num }}%;"></div>
                    </div>
                </div>

                <div class="grid">
                    <div class="card">
                        <div class="label">Будинок</div>
                        <div class="value small" id="loadVal">{{ data.load_kw }} кВт</div>
                        <div class="sub-status">Споживання</div>
                    </div>

                    <div class="card">
                        <div class="label">Батарея</div>
                        <div class="value small" id="batVal">{{ data.bat_kw }} кВт</div>
                        <div class="sub-status {{ data.bat_class }}" id="batStatus">{{ data.bat_status }}</div>
                    </div>
                </div>

                <div class="grid">
                    <div class="card">
                        <div class="label">Мережа</div>
                        <div class="value small" id="siteVal">{{ data.site_kw }} кВт</div>
                        <div class="sub-status {{ data.site_class }}" id="siteStatus">{{ data.site_status }}</div>
                    </div>

                    <div class="card">
                        <div class="label">Ліміт резерву</div>
                        <div class="value small" id="reserveVal">{{ data.reserve }}%</div>
                        <div class="sub-status">Мін. запас</div>
                    </div>
                </div>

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

                <!-- Графік напруги по фазах у лівому нижньому куті -->
                <div class="card">
                    <div class="label">Напруга по фазах (В)</div>
                    <div class="chart-container-small">
                        <canvas id="voltageChart"></canvas>
                    </div>
                </div>
            </div>

            <!-- ПРАВА КОЛОНКА: перемикач періоду та графіки заряду й потужності -->
            <div class="col-right">
                <div class="range-switcher">
                    <button type="button" class="range-btn" data-range="15m" onclick="setRange('15m')">15 хв</button>
                    <button type="button" class="range-btn active" data-range="1h" onclick="setRange('1h')">1 год</button>
                    <button type="button" class="range-btn" data-range="6h" onclick="setRange('6h')">6 год</button>
                    <button type="button" class="range-btn" data-range="24h" onclick="setRange('24h')">24 год</button>
                </div>

                <div class="card">
                    <div class="label">Історія заряду батареї (%)</div>
                    <div class="chart-container">
                        <canvas id="socChart"></canvas>
                    </div>
                </div>

                <div class="card">
                    <div class="label">Потужність (кВт)</div>
                    <div class="chart-container">
                        <canvas id="powerChart"></canvas>
                    </div>
                </div>
            </div>
        </div>

        <div class="footer">
            <span id="liveDot" class="live-dot"></span>
            <span id="syncStatus">Живе оновлення кожні 5 сек. • Оновлено о {{ data.updated_at }}</span><br>
            <button type="button" class="btn" onclick="fetchDashboardData()">Оновити зараз</button>
        </div>
    </div>

    <script>
        const initialHistory = {{ history_json | safe }};
        let currentRange = '1h';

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
                datasets: [{
                    label: 'Заряд (%)',
                    data: initialHistory.map(i => i.level),
                    borderColor: '#4caf50',
                    backgroundColor: 'rgba(76, 175, 80, 0.15)',
                    borderWidth: 2,
                    fill: true,
                    pointRadius: 0,
                    tension: 0.2
                }]
            },
            options: {
                ...commonOptions,
                plugins: { legend: { display: false } },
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
                        label: 'Мережа',
                        data: initialHistory.map(i => i.site),
                        borderColor: '#ff9800',
                        borderWidth: 1.5,
                        pointRadius: 0,
                        tension: 0.2
                    },
                    {
                        label: 'Батарея',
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
                    x: {
                        ticks: { color: '#888', maxTicksLimit: 6, font: { size: 10 } },
                        grid: { color: '#2a2a2a' }
                    },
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

                document.getElementById('levelVal').textContent = payload.level + '%';
                document.getElementById('levelBar').style.width = payload.level_num + '%';
                document.getElementById('loadVal').textContent = payload.load_kw + ' кВт';
                document.getElementById('batVal').textContent = payload.bat_kw + ' кВт';

                const batStatusEl = document.getElementById('batStatus');
                batStatusEl.textContent = payload.bat_status;
                batStatusEl.className = 'sub-status ' + payload.bat_class;

                document.getElementById('siteVal').textContent = payload.site_kw + ' кВт';
                const siteStatusEl = document.getElementById('siteStatus');
                siteStatusEl.textContent = payload.site_status;
                siteStatusEl.className = 'sub-status ' + payload.site_class;

                document.getElementById('reserveVal').textContent = payload.reserve + '%';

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

                document.getElementById('syncStatus').textContent =
                    'Живе оновлення кожні 5 сек. • Оновлено о ' + payload.updated_at;

                const hist = payload.history || [];
                const labels = hist.map(i => i.time);

                socChart.data.labels = labels;
                socChart.data.datasets[0].data = hist.map(i => i.level);
                socChart.update('none');

                powerChart.data.labels = labels;
                powerChart.data.datasets[0].data = hist.map(i => i.load);
                powerChart.data.datasets[1].data = hist.map(i => i.site);
                powerChart.data.datasets[2].data = hist.map(i => i.battery);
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
        snapshot = get_current_snapshot("1h")
        return render_template_string(
            HTML_TEMPLATE,
            data=snapshot,
            history_json=json.dumps(snapshot["history"]),
            error=None
        )
    except Exception as e:
        empty_data = {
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
    range_key = request.args.get("range", "1h")
    if range_key not in RANGES_SECONDS:
        range_key = "1h"
    try:
        return jsonify(get_current_snapshot(range_key))
    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
