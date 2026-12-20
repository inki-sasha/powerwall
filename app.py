import csv
from datetime import datetime
import hmac
import io
import json
import os
from flask import Flask, Response, jsonify, render_template, request
from deye_service import get_deye_snapshot, start_deye_worker
from history_db import get_all_energy_rows, get_telemetry_export_rows
from powerwall_service import (
    PW_HOST,
    get_current_snapshot,
    send_telegram,
    set_powerwall_reserve,
    start_powerwall_worker
)
from voltage_settings import load_voltage_settings, save_voltage_settings


def load_env_file(path="/home/sasha/powerwall/.env"):
    if not os.path.exists(path):
        return
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip()
                if val and val[0] not in ('"', "'") and "#" in val:
                    val = val.split("#", 1)[0].strip()
                if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
                    val = val[1:-1]
                os.environ.setdefault(key, val)
    except Exception:
        pass


load_env_file()

app = Flask(__name__)

SETTINGS_PASSWORD = os.getenv("SETTINGS_PASSWORD", "")

start_deye_worker()
start_powerwall_worker()


def check_settings_password(provided):
    if not SETTINGS_PASSWORD:
        return False, "Пароль не налаштовано у файлі .env (SETTINGS_PASSWORD)"
    if not provided or not isinstance(provided, str):
        return False, "Введіть пароль"
    if hmac.compare_digest(provided, SETTINGS_PASSWORD):
        return True, "Доступ дозволено"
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
            "voltage_settings": load_voltage_settings(),
            "automation": {"charge_paused": False, "forced_offgrid": False},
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
            "updated_at": "--:--:--"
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
    if range_key not in ("30m", "2h", "8h", "24h"):
        range_key = "2h"
    try:
        return jsonify(get_current_snapshot(range_key))
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/auth-settings", methods=["POST"])
def api_auth_settings():
    body = request.get_json(silent=True) or {}
    ok, msg = check_settings_password(body.get("password", ""))
    status_code = 200 if ok else 401
    return jsonify({"ok": ok, "message": msg}), status_code


@app.route("/api/reserve", methods=["POST"])
def api_reserve():
    body = request.get_json(silent=True) or {}
    auth_ok, auth_msg = check_settings_password(body.get("password", ""))
    if not auth_ok:
        return jsonify({"ok": False, "message": auth_msg}), 401

    if "reserve" not in body:
        return jsonify({"ok": False, "message": "Не передано значення reserve"}), 400
    ok, msg = set_powerwall_reserve(body["reserve"])
    status_code = 200 if ok else 500
    return jsonify({"ok": ok, "message": msg}), status_code


@app.route("/api/voltage-settings", methods=["POST"])
def api_voltage_settings():
    body = request.get_json(silent=True) or {}
    auth_ok, auth_msg = check_settings_password(body.get("password", ""))
    if not auth_ok:
        return jsonify({"ok": False, "message": auth_msg}), 401

    ok, msg, saved = save_voltage_settings(body.get("settings", {}))
    status_code = 200 if ok else 400
    return jsonify({"ok": ok, "message": msg, "settings": saved}), status_code


@app.route("/api/test-alert", methods=["POST"])
def api_test_alert():
    body = request.get_json(silent=True) or {}
    auth_ok, auth_msg = check_settings_password(body.get("password", ""))
    if not auth_ok:
        return jsonify({"ok": False, "message": auth_msg}), 401

    target = body.get("target", "")
    v_settings = load_voltage_settings()

    if target == "powerwall":
        thresh = v_settings.get("pw_low_bat_pct", 20)
        try:
            snap = get_current_snapshot("30m")
            lvl = snap.get("level", "—")
            load_kw = snap.get("load_kw", "—")
        except Exception:
            lvl = "—"
            load_kw = "—"
        msg_text = (
            f"🧪 <b>ТЕСТ: Низький заряд Powerwall</b>\n"
            f"🔋 Поточний заряд: <b>{lvl}%</b> (заданий поріг: <b>{thresh}%</b>)\n"
            f"🏠 Споживання будинку: <b>{load_kw} кВт</b>"
        )
    elif target == "deye":
        thresh = v_settings.get("deye_low_bat_pct", 20)
        deye = get_deye_snapshot()
        soc = deye.get("soc", "—")
        bat_v = deye.get("bat_v", "—")
        load_w = deye.get("load_w", "—")
        msg_text = (
            f"🧪 <b>ТЕСТ: Низький заряд Deye</b>\n"
            f"🔋 Поточний заряд: <b>{soc}%</b> (заданий поріг: <b>{thresh}%</b>)\n"
            f"⚡ Напруга АКБ Deye: <b>{bat_v} В</b>\n"
            f"🔌 Навантаження Deye: <b>{load_w} Вт</b>"
        )
    elif target == "pw_comm":
        msg_text = (
            f"🧪 <b>ТЕСТ: Втрата зв'язку з Tesla Powerwall</b>\n"
            f"⚠️ Шлюз <code>{PW_HOST}</code> не відповідає на запити."
        )
    elif target == "deye_comm":
        deye_ip = os.getenv("DEYE_IP", "192.168.21.11")
        msg_text = (
            f"🧪 <b>ТЕСТ: Втрата зв'язку з інвертором Deye</b>\n"
            f"📡 Логер Solarman (<code>{deye_ip}</code>) не відповідає на запити."
        )
    else:
        return jsonify({"ok": False, "message": "Невідомий тип сповіщення"}), 400

    ok, tg_msg = send_telegram(msg_text)
    if ok:
        return jsonify({"ok": True, "message": "Тестове сповіщення надіслано в Telegram"})
    return jsonify({"ok": False, "message": f"Помилка Telegram: {tg_msg}"}), 500


@app.route("/api/export")
def api_export():
    dataset = request.args.get("dataset", "energy")
    fmt = request.args.get("format", "csv")
    hours = request.args.get("hours", "24")
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M")

    if dataset == "telemetry":
        try:
            h_int = max(1, min(720, int(hours)))
        except ValueError:
            h_int = 24
        rows = get_telemetry_export_rows(h_int)
        headers = [
            "Дата і час",
            "Powerwall (%)",
            "Будинок (кВт)",
            "Мережа (кВт)",
            "АКБ PW (кВт)",
            "Фаза L1 (В)",
            "Фаза L2 (В)",
            "Фаза L3 (В)",
            "Deye (%)",
            "Deye навантаження (кВт)"
        ]
        base_name = f"telemetry_{h_int}h_{stamp}"
    else:
        daily_rows, monthly_rows = get_all_energy_rows()
        base_name = f"energy_stats_{stamp}"

    if fmt == "xlsx":
        try:
            import openpyxl
            wb = openpyxl.Workbook()
            if dataset == "telemetry":
                ws = wb.active
                ws.title = "Телеметрія"
                ws.append(headers)
                for r in rows:
                    ws.append(list(r))
            else:
                ws_d = wb.active
                ws_d.title = "Подобово"
                ws_d.append(["Дата", "Споживання (кВт·год)"])
                for d_k, kwh in daily_rows:
                    ws_d.append([d_k, kwh])

                ws_m = wb.create_sheet(title="Помісячно")
                ws_m.append(["Місяць", "Споживання (кВт·год)"])
                for m_k, kwh in monthly_rows:
                    ws_m.append([m_k, kwh])

            buf = io.BytesIO()
            wb.save(buf)
            buf.seek(0)
            return Response(
                buf.getvalue(),
                mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={"Content-Disposition": f"attachment; filename={base_name}.xlsx"}
            )
        except ImportError:
            # Якщо openpyxl не встановлено — формуємо Excel-сумісний HTML (.xls) без зовнішніх пакетів
            html_parts = [
                '<html><head><meta charset="utf-8"></head><body>'
            ]
            if dataset == "telemetry":
                html_parts.append("<table border='1'><tr>" + "".join(f"<th>{h}</th>" for h in headers) + "</tr>")
                for r in rows:
                    cells = "".join(f"<td>{'' if v is None else str(v).replace('.', ',')}</td>" for v in r)
                    html_parts.append(f"<tr>{cells}</tr>")
                html_parts.append("</table>")
            else:
                html_parts.append("<h3>Помісячне споживання</h3><table border='1'><tr><th>Місяць</th><th>Споживання (кВт·год)</th></tr>")
                for m_k, kwh in monthly_rows:
                    html_parts.append(f"<tr><td>{m_k}</td><td>{str(kwh).replace('.', ',')}</td></tr>")
                html_parts.append("</table><br><h3>Подобове споживання</h3><table border='1'><tr><th>Дата</th><th>Споживання (кВт·год)</th></tr>")
                for d_k, kwh in daily_rows:
                    html_parts.append(f"<tr><td>{d_k}</td><td>{str(kwh).replace('.', ',')}</td></tr>")
                html_parts.append("</table>")
            html_parts.append("</body></html>")
            return Response(
                "\ufeff" + "".join(html_parts),
                mimetype="application/vnd.ms-excel; charset=utf-8",
                headers={"Content-Disposition": f"attachment; filename={base_name}.xls"}
            )

    # CSV (UTF-8 з BOM і роздільником ';' — відкривається в Excel одним кліком із правильними колонками)
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    if dataset == "telemetry":
        writer.writerow(headers)
        for r in rows:
            writer.writerow(["" if v is None else str(v).replace(".", ",") for v in r])
    else:
        writer.writerow(["Тип періоду", "Період", "Споживання (кВт·год)"])
        for m_k, kwh in monthly_rows:
            writer.writerow(["Місяць", m_k, str(kwh).replace(".", ",")])
        for d_k, kwh in daily_rows:
            writer.writerow(["Доба", d_k, str(kwh).replace(".", ",")])

    csv_bytes = ("\ufeff" + out.getvalue()).encode("utf-8")
    return Response(
        csv_bytes,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={base_name}.csv"}
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
