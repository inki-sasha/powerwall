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
    <meta http-equiv="refresh" content="30">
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
        .label {
            font-size: 13px;
            text-transform: uppercase;
            letter-spacing: 0.8px;
            color: #9e9e9e;
            margin-bottom: 8px;
        }
        .value {
            font-size: 32px;
            font-weight: 700;
            color: #ffffff;
        }
        .value.mode {
            font-size: 20px;
            color: #4caf50;
        }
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
                    <div class="progress-fill" style="width: {{ level }}%;"></div>
                </div>
            </div>

            <div class="card">
                <div class="label">Ліміт резерву</div>
                <div class="value">{{ reserve }}%</div>
            </div>

            <div class="card">
                <div class="label">Режим роботи</div>
                <div class="value mode">{{ mode }}</div>
            </div>
        {% endif %}

        <div class="footer">
            Оновлюється автоматично кожні 30 сек.<br>
            <a href="/" class="btn">Оновити зараз</a>
        </div>
    </div>
</body>
</html>
"""

@app.route("/")
def index():
    try:
        level = pw.level()
        reserve = pw.get_reserve()
        raw_mode = pw.get_mode()

        level_str = f"{round(level, 1)}" if level is not None else "—"
        reserve_str = f"{round(reserve)}" if reserve is not None else "—"
        mode_str = MODE_NAMES.get(raw_mode, raw_mode or "Невідомо")

        return render_template_string(
            HTML_TEMPLATE,
            level=level_str,
            reserve=reserve_str,
            mode=mode_str,
            error=None
        )
    except Exception as e:
        return render_template_string(
            HTML_TEMPLATE,
            error=str(e)
        )

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
