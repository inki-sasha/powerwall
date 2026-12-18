import json
import os
import threading
import time
from datetime import datetime
from flask import Flask, jsonify, render_template_string, request
import pypowerwall

app = Flask(__name__)

# Підключення в режимі TEDAPI до внутрішньої IP шлюзу
pw = pypowerwall.Powerwall(
    host="192.168.91.1",
    password="",
    email="",
    gw_pwd="HLBYDSHMDA"
)

HISTORY_FILE = "/home/sasha/powerwall/history.json"
MAX_POINTS = 17280  # 24 години при інтервалі 5 секунд (24 * 3600 / 5)
history_lock = threading.Lock()

MODE_NAMES = {
    "self_consumption": "Власне споживання (Self-Powered)",
    "backup": "Тільки резерв (Backup Only)",
    "autonomous": "Автономний / За тарифом (Time-Based Control)"
}

# Доступні періоди відображення у секундах
RANGES_SECONDS = {
    "15m": 15 * 60,
    "1h": 60 * 60,
    "6h": 6 * 60 * 60,
    "24h": 24 * 60 * 60
}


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
        # Відбираємо точки за потрібний часовий відрізок
        filtered = [
            p for p in history_data
            if p.get("ts", 0) >= cutoff_ts
        ]
        # Якщо старі записи без поля ts, беремо останні N точок
        if not filtered and history_data:
            fallback_count = min(len(history_data), seconds // 5)
            filtered = history_data[-fallback_count:]

    # Обмежуємо кількість точок на графіку до ~360 для плавної отрисовки на 6г/24г
    max_chart_points = 360
    if len(filtered) > max_chart_points:
        step = len(filtered) / max_chart_points
        sampled = [filtered[int(i * step)] for i in range(max_chart_points)]
        if sampled[-1] != filtered[-1]:
            sampled.append(filtered[-1])
        return sampled

    return filtered


def background_collector():
    """Фоновий потік, який кожні 5 секунд записує показники для графіків."""
    tick = 0
    while True:
        try:
            level = pw.level()
            power_data = pw.power() or {}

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
                    "battery": round(bat_w / 1000, 2)    # + розряд, - заряд
                }

                with history_lock:
                    history_data.append(point)
                    if len(history_data) > MAX_POINTS:
                        del history_data[0]

                    # Зберігаємо файл на диск раз на хвилину (кожні 12 циклів по 5 сек)
                    tick += 1
                    if tick >= 12:
                        save_history(history_data)
                        tick = 0
        except Exception:
            pass

        time.sleep(5)


# Запускаємо збір історії у фоні при старті програми
collector_thread = threading.Thread(target=background_collector, daemon=True)
collector_thread.start()


def format_kw(watts):
    if watts is None:
        return "—"
    return f"{abs(watts) / 1000:.2f}"


def get_current_snapshot(range_key="1h"):
    level = pw.level()
    reserve = pw.get_reserve()
    raw_mode = pw.get_mode()
    power_data = pw.power() or {}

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
    mode_str = MODE_NAMES.get(raw_mode, raw_mode or "Невідомо")

    return {
        "level": level_str,
        "level_num": level_num,
        "reserve": reserve_str,
        "mode": mode_str,
        "load_kw": format_kw(load_w),
        "bat_kw": format_kw(bat_w),
        "bat_status": bat_status,
        "bat_class": bat_class,
        "site_kw": format_kw(site_w),
        "site_status": site_status,
        "site_class": site_class,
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
            max-width: 600px;
        }
        h1 {
            font-size: 22px;
            font-weight: 600;
            margin-bottom: 20px;
            text-align: center;
            color: #e0e0e0;
        }
        .card {
            background-color: #1e1e1e;
            border-radius: 14px;
            padding: 20px;
            margin-bottom: 16px;
            box-shadow: 0 4px 12px rgba(0, 0, 0, 0.3);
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
        .value.mode {
            font-size: 18px;
            color: #4caf50;
        }
        .sub-status {
            font-size: 13px;
            margin-top: 4px;
            color: #b0b0b0;
        }
        .status-green { color: #4caf50; }
        .status-orange { color: #ff9800; }
        .status-blue { color: #42a5f5; }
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
            height: 210px;
            width: 100%;
            margin-top: 10px;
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

        <div id="mainContent" class="{{ 'hidden' if error else '' }}">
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

            <div class="card">
                <div class="label">Режим роботи</div>
                <div class="value mode" id="modeVal">{{ data.mode }}</div>
            </div>

            <!-- Перемикач періоду історії -->
            <div class="range-switcher">
                <button type="button" class="range-btn" data-range="15m" onclick="setRange('15m')">15 хв</button>
                <button type="button" class="range-btn active" data-range="1h" onclick="setRange('1h')">1 год</button>
                <button type="button" class="range-btn" data-range="6h" onclick="setRange('6h')">6 год</button>
                <button type="button" class="range-btn" data-range="24h" onclick="setRange('24h')">24 год</button>
            </div>

            <!-- Графік рівня заряду -->
            <div class="card">
                <div class="label">Історія заряду батареї (%)</div>
                <div class="chart-container">
                    <canvas id="socChart"></canvas>
                </div>
            </div>

            <!-- Графік потужності -->
            <div class="card">
                <div class="label">Потужність (кВт)</div>
                <div class="chart-container">
                    <canvas id="powerChart"></canvas>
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
                document.getElementById('modeVal').textContent = payload.mode;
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
            "mode": "Невідомо",
            "load_kw": "—",
            "bat_kw": "—",
            "bat_status": "",
            "bat_class": "",
            "site_kw": "—",
            "site_status": "",
            "site_class": "",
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
