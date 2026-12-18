from flask import Flask, render_template_string
import pypowerwall

app = Flask(__name__)

# Ініціалізуємо підключення один раз при старті сервера
# Підключення в режимі TEDAPI до внутрішньої IP шлюзу
pw = pypowerwall.Powerwall(
    host="192.168.91.1",
    password="",
    email="",
    gw_pwd="HLBYDSHMDA"
)

# Словник для перекладу системних назв режимів українською
MODE_NAMES = {
    "self_consumption": "Власне споживання (Self-Powered)",
    "backup": "Тільки резерв (Backup Only)",
    "autonomous": "Автономний / За тарифом (Time-Based Control)"
}

HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="uk">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta http-equiv="refresh" content="15">
    <title>Tesla Powerwall — Моніторинг</title>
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
            max-width: 480px;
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
        .error {
            background-color: #3b1818;
            border: 1px solid #d32f2f;
            color: #ffcdd2;
            padding: 16px;
            border-radius: 12px;
            font-size: 14px;
            line-height: 1.5;
        }
        .footer {
            text-align: center;
            font-size: 12px;
            color: #666;
            margin-top: 20px;
        }
        .btn {
            display: inline-block;
            margin-top: 10px;
            padding: 8px 16px;
            background: #2c2c2c;
            color: #fff;
            text-decoration: none;
            border-radius: 8px;
            font-size: 13px;
        }
    </style>
</head>
<body>
    <div class="dashboard">
        <h1>Tesla Powerwall</h1>

        {% if error %}
            <div class="error">
                <strong>Помилка отримання даних:</strong><br>
                {{ error }}
            </div>
        {% else %}
            <div class="card">
                <div class="label">Рівень заряду</div>
                <div class="value">{{ level }}%</div>
                <div class="progress-bar">
                    <div class="progress-fill" style="width: {{ level_num }}%;"></div>
                </div>
            </div>

            <div class="grid">
                <div class="card">
                    <div class="label">Будинок</div>
                    <div class="value small">{{ load_kw }} кВт</div>
                    <div class="sub-status">Споживання</div>
                </div>

                <div class="card">
                    <div class="label">Батарея</div>
                    <div class="value small">{{ bat_kw }} кВт</div>
                    <div class="sub-status {{ bat_class }}">{{ bat_status }}</div>
                </div>
            </div>

            <div class="grid">
                <div class="card">
                    <div class="label">Мережа</div>
                    <div class="value small">{{ site_kw }} кВт</div>
                    <div class="sub-status {{ site_class }}">{{ site_status }}</div>
                </div>

                <div class="card">
                    <div class="label">Ліміт резерву</div>
                    <div class="value small">{{ reserve }}%</div>
                    <div class="sub-status">Мін. запас</div>
                </div>
            </div>

            <div class="card">
                <div class="label">Режим роботи</div>
                <div class="value mode">{{ mode }}</div>
            </div>
        {% endif %}

        <div class="footer">
            Оновлюється автоматично кожні 15 сек.<br>
            <a href="/" class="btn">Оновити зараз</a>
        </div>
    </div>
</body>
</html>
"""

def format_kw(watts):
    if watts is None:
        return "—"
    return f"{abs(watts) / 1000:.2f}"

@app.route("/")
def index():
    try:
        level = pw.level()
        reserve = pw.get_reserve()
        raw_mode = pw.get_mode()
        power_data = pw.power() or {}

        # Значення у ватах
        site_w = power_data.get("site", 0) or 0
        load_w = power_data.get("load", 0) or 0
        bat_w = power_data.get("battery", 0) or 0

        # Статус батареї: у pypowerwall від'ємне значення = заряджання, додатне = розряджання
        if bat_w < -20:
            bat_status = "Заряджається"
            bat_class = "status-blue"
        elif bat_w > 20:
            bat_status = "Розряджається"
            bat_class = "status-orange"
        else:
            bat_status = "Очікування"
            bat_class = ""

        # Статус мережі: додатне = споживання з мережі, від'ємне = віддача в мережу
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

        return render_template_string(
            HTML_TEMPLATE,
            level=level_str,
            level_num=level_num,
            reserve=reserve_str,
            mode=mode_str,
            load_kw=format_kw(load_w),
            bat_kw=format_kw(bat_w),
            bat_status=bat_status,
            bat_class=bat_class,
            site_kw=format_kw(site_w),
            site_status=site_status,
            site_class=site_class,
            error=None
        )
    except Exception as e:
        return render_template_string(
            HTML_TEMPLATE,
            error=str(e)
        )

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
