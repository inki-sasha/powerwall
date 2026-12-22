import csv
import hmac
import io
import json
import os
from datetime import datetime
from flask import Flask, Response, jsonify, render_template, request


def load_env_file(env_path=None):
    """Завантажує змінні оточення з файлу .env без зовнішніх бібліотек."""
    if env_path is None:
        base_dir = os.path.dirname(os.path.abspath(__file__))
        env_path = os.path.join(base_dir, ".env")
    if not os.path.exists(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip()
                if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                    val = val[1:-1]
                elif "#" in val:
                    val = val.split("#", 1)[0].strip()
                if key and key not in os.environ:
                    os.environ[key] = val
    except Exception:
        pass


load_env_file()

from deye_service import get_deye_snapshot, start_deye_worker  # noqa: E402
from history_db import (  # noqa: E402
    RANGES_SECONDS,
    get_energy_export_rows,
    get_telemetry_export_rows
)
from powerwall_service import (  # noqa: E402
    DEYE_IP,
    PW_HOST,
    get_current_snapshot,
    send_telegram,
    set_powerwall_reserve,
    start_powerwall_worker
)
from voltage_settings import get_voltage_settings, save_voltage_settings  # noqa: E402

app = Flask(__name__)

SETTINGS_PASSWORD = os.getenv("SETTINGS_PASSWORD", "").strip()

start_deye_worker()
start_powerwall_worker()


def check_settings_password(provided_pwd):
    """Перевіряє пароль доступу до налаштувань."""
    if not SETTINGS_PASSWORD:
        return False, "Пароль SETTINGS_PASSWORD не задано у файлі .env"
    if not isinstance(provided_pwd, str) or not provided_pwd:
        return False, "Введіть пароль"
    if hmac.compare_digest(provided_pwd.encode("utf-8"), SETTINGS_PASSWORD.encode("utf-8")):
        return True, "OK"
    return False, "Невірний пароль"


@app.route("/")
def index():
    try:
        snapshot = get_current_snapshot("2h")
        return render_template(
            "index.html",
            data=snapshot,
            history_json=json.dumps(snapshot["history"]),
            error=None
        )
    except Exception as e:
        empty_data = {
            "pw_online": False,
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
            "automation": {
                "charge_paused": False,
                "forced_offgrid": False,
                "fast_charge_active": False
            },
            "voltage_settings": get_voltage_settings(),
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
        return jsonify(get_current_snapshot(range_key))
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/settings/auth", methods=["POST"])
def api_settings_auth():
    payload = request.get_json(silent=True) or {}
    ok, msg = check_settings_password(payload.get("password", ""))
    if not ok:
        return jsonify({"ok": False, "error": msg}), 401
    return jsonify({
        "ok": True,
        "voltage_settings": get_voltage_settings()
    })


@app.route("/api/reserve", methods=["POST"])
def api_reserve():
    payload = request.get_json(silent=True) or {}
    ok, msg = check_settings_password(payload.get("password", ""))
    if not ok:
        return jsonify({"ok": False, "error": msg}), 401

    if "reserve" not in payload:
        return jsonify({"ok": False, "error": "Не вказано значення reserve"}), 400
    try:
        target = int(payload["reserve"])
        if target < 0 or target > 100:
            return jsonify({"ok": False, "error": "Резерв має бути від 0 до 100%"}), 400
        applied = set_powerwall_reserve(target)
        return jsonify({"ok": True, "reserve": applied})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/voltage-settings", methods=["POST"])
def api_voltage_settings():
    payload = request.get_json(silent=True) or {}
    ok, msg = check_settings_password(payload.get("password", ""))
    if not ok:
        return jsonify({"ok": False, "error": msg}), 401

    try:
        saved = save_voltage_settings(payload)
        return jsonify({"ok": True, "voltage_settings": saved})
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/test-alert", methods=["POST"])
def api_test_alert():
    payload = request.get_json(silent=True) or {}
    ok, msg = check_settings_password(payload.get("password", ""))
    if not ok:
        return jsonify({"ok": False, "error": msg}), 401

    target = str(payload.get("target", "")).strip().lower()
    vs = get_voltage_settings()

    try:
        if target == "powerwall":
            threshold = int(round(float(payload.get("pw_low_bat_pct", vs.get("pw_low_bat_pct", 25)))))
            snap = get_current_snapshot("30m")
            text = (
                f"🧪 <b>[ТЕСТ] Низький заряд Powerwall</b>\n"
                f"🔋 Поточний заряд: <b>{snap.get('level', '—')}%</b> (поріг ≤ {threshold}%)\n"
                f"🏠 Споживання будинку: <b>{snap.get('load_kw', '—')} кВт</b>"
            )
            sent, err_msg = send_telegram(text)
            if not sent:
                return jsonify({"ok": False, "error": err_msg}), 500
            return jsonify({"ok": True, "message": "Тестове сповіщення Powerwall надіслано"})

        if target == "deye":
            threshold = int(round(float(payload.get("deye_low_bat_pct", vs.get("deye_low_bat_pct", 20)))))
            deye = get_deye_snapshot()
            text = (
                f"🧪 <b>[ТЕСТ] Низький заряд Deye</b>\n"
                f"🪫 Поточний заряд: <b>{deye.get('soc', '—')}%</b> ({deye.get('bat_v', '—')} В, поріг ≤ {threshold}%)\n"
                f"⚡ Навантаження Deye: <b>{deye.get('load_w', '—')} Вт</b>"
            )
            sent, err_msg = send_telegram(text)
            if not sent:
                return jsonify({"ok": False, "error": err_msg}), 500
            return jsonify({"ok": True, "message": "Тестове сповіщення Deye надіслано"})

        if target == "pw_comm":
            text = (
                f"🧪 <b>[ТЕСТ] Втрачено зв'язок з Tesla Powerwall</b>\n"
                f"🌐 Шлюз ({PW_HOST}) не відповідає на запити"
            )
            sent, err_msg = send_telegram(text)
            if not sent:
                return jsonify({"ok": False, "error": err_msg}), 500
            return jsonify({"ok": True, "message": "Тест втрати зв'язку Powerwall надіслано"})

        if target == "deye_comm":
            deye = get_deye_snapshot()
            text = (
                f"🧪 <b>[ТЕСТ] Втрачено зв'язок з інвертором Deye</b>\n"
                f"🌐 Логер ({DEYE_IP}) не відповідає\n"
                f"🔋 Останній відомий заряд АКБ Deye: <b>{deye.get('soc', '—')}%</b>"
            )
            sent, err_msg = send_telegram(text)
            if not sent:
                return jsonify({"ok": False, "error": err_msg}), 500
            return jsonify({"ok": True, "message": "Тест втрати зв'язку Deye надіслано"})

        return jsonify({"ok": False, "error": "Невідомий тип тестового сповіщення"}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/export")
def api_export():
    dataset = request.args.get("dataset", "energy").strip().lower()
    fmt = request.args.get("format", "csv").strip().lower()
    now_tag = datetime.now().strftime("%Y-%m-%d_%H-%M")

    try:
        if dataset == "telemetry":
            hours = int(request.args.get("hours", 24))
            headers, rows = get_telemetry_export_rows(hours=hours)
            base_name = f"telemetry_{hours}h_{now_tag}"
        else:
            headers, rows = get_energy_export_rows()
            base_name = f"energy_stats_{now_tag}"

        if fmt in ("excel", "xlsx", "xls"):
            try:
                import openpyxl
                wb = openpyxl.Workbook()
                ws = wb.active
                ws.title = "Статистика"
                ws.append(headers)
                for r in rows:
                    ws.append(r)
                buf = io.BytesIO()
                wb.save(buf)
                buf.seek(0)
                return Response(
                    buf.getvalue(),
                    mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{base_name}.xlsx"'}
                )
            except ImportError:
                def esc(v):
                    s = "" if v is None else str(v)
                    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

                lines = [
                    '<?xml version="1.0" encoding="UTF-8"?>',
                    '<?mso-application progid="Excel.Sheet"?>',
                    '<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" '
                    'xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">',
                    '<Worksheet ss:Name="Stats"><Table>'
                ]
                lines.append("<Row>" + "".join(
                    f'<Cell><Data ss:Type="String">{esc(h)}</Data></Cell>' for h in headers
                ) + "</Row>")
                for r in rows:
                    cells = []
                    for val in r:
                        if isinstance(val, (int, float)) and val is not None:
                            cells.append(f'<Cell><Data ss:Type="Number">{val}</Data></Cell>')
                        else:
                            cells.append(f'<Cell><Data ss:Type="String">{esc(val)}</Data></Cell>')
                    lines.append("<Row>" + "".join(cells) + "</Row>")
                lines.append("</Table></Worksheet></Workbook>")
                xml_bytes = "\n".join(lines).encode("utf-8")
                return Response(
                    xml_bytes,
                    mimetype="application/vnd.ms-excel; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{base_name}.xls"'}
                )

        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=";", lineterminator="\r\n")
        writer.writerow(headers)
        for r in rows:
            formatted_row = [
                str(v).replace(".", ",") if isinstance(v, float) else ("" if v is None else v)
                for v in r
            ]
            writer.writerow(formatted_row)

        csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
        return Response(
            csv_bytes,
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{base_name}.csv"'}
        )
    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
