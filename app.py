import hmac
import json
import os
from datetime import datetime
from flask import Flask, jsonify, render_template, request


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

SETTINGS_PASSWORD = os.getenv("SETTINGS_PASSWORD", "")

from deye_service import get_deye_snapshot, start_deye_worker
from powerwall_service import (
    RANGES_SECONDS,
    get_current_snapshot,
    set_powerwall_reserve,
    start_powerwall_worker
)
from voltage_settings import load_voltage_settings, save_voltage_settings

app = Flask(__name__)

start_deye_worker()
start_powerwall_worker()


def check_settings_password(candidate):
    if not SETTINGS_PASSWORD:
        return False, "У файлі .env не задано SETTINGS_PASSWORD"
    if not isinstance(candidate, str) or not candidate:
        return False, "Введіть пароль налаштувань"
    if hmac.compare_digest(candidate, SETTINGS_PASSWORD):
        return True, "Доступ дозволено"
    return False, "Невірний пароль"


@app.route("/")
def index():
    v_settings = load_voltage_settings()
    try:
        snapshot = get_current_snapshot("2h")
        snapshot["voltage_settings"] = v_settings
        return render_template(
            "index.html",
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
            "reserve_num": 0,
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
            "voltage_settings": v_settings,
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
        return render_template(
            "index.html",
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
        snapshot = get_current_snapshot(range_key)
        snapshot["voltage_settings"] = load_voltage_settings()
        return jsonify(snapshot)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/auth-settings", methods=["POST"])
def api_auth_settings():
    body = request.get_json(silent=True) or {}
    ok, msg = check_settings_password(body.get("password", ""))
    return jsonify({"ok": ok, "message": msg}), (200 if ok else 401)


@app.route("/api/reserve", methods=["POST"])
def api_reserve():
    body = request.get_json(silent=True) or {}
    auth_ok, auth_msg = check_settings_password(body.get("password", ""))
    if not auth_ok:
        return jsonify({"ok": False, "message": auth_msg}), 401

    if "reserve" not in body:
        return jsonify({"ok": False, "message": "Не передано значення reserve"}), 400

    ok, msg = set_powerwall_reserve(body["reserve"])
    status_code = 200 if ok else 400
    return jsonify({"ok": ok, "message": msg}), status_code


@app.route("/api/voltage-settings", methods=["GET", "POST"])
def api_voltage_settings():
    if request.method == "GET":
        return jsonify({"ok": True, "settings": load_voltage_settings()})

    body = request.get_json(silent=True) or {}
    auth_ok, auth_msg = check_settings_password(body.get("password", ""))
    if not auth_ok:
        return jsonify({"ok": False, "message": auth_msg}), 401

    ok, msg, settings = save_voltage_settings(body.get("settings"))
    return jsonify({"ok": ok, "message": msg, "settings": settings}), (200 if ok else 400)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
