import json
import os
import threading

VOLTAGE_SETTINGS_FILE = os.getenv("VOLTAGE_SETTINGS_FILE", "/home/sasha/powerwall/voltage_settings.json")

DEFAULT_LOW_PW = int(round(float(os.getenv("LOW_BATTERY_THRESHOLD", "20"))))

DEFAULT_VOLTAGE_SETTINGS = {
    "charge_stop_v": 190.0,
    "charge_start_v": 200.0,
    "offgrid_enter_v": 175.0,
    "offgrid_exit_v": 195.0,
    "min_reserve_pct": 20,
    "max_reserve_pct": 95,
    "pw_low_bat_pct": DEFAULT_LOW_PW,
    "deye_low_bat_pct": 20
}

INT_KEYS = ("min_reserve_pct", "max_reserve_pct", "pw_low_bat_pct", "deye_low_bat_pct")
FLOAT_KEYS = ("charge_stop_v", "charge_start_v", "offgrid_enter_v", "offgrid_exit_v")

_settings_lock = threading.Lock()


def load_voltage_settings():
    with _settings_lock:
        if os.path.exists(VOLTAGE_SETTINGS_FILE):
            try:
                with open(VOLTAGE_SETTINGS_FILE, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    merged = dict(DEFAULT_VOLTAGE_SETTINGS)
                    for k in DEFAULT_VOLTAGE_SETTINGS:
                        if k in raw and raw[k] is not None:
                            if k in INT_KEYS:
                                merged[k] = int(round(float(raw[k])))
                            else:
                                merged[k] = round(float(raw[k]), 1)
                    return merged
            except Exception:
                pass
        return dict(DEFAULT_VOLTAGE_SETTINGS)


def save_voltage_settings(payload):
    if not isinstance(payload, dict):
        return False, "Некоректний формат параметрів", load_voltage_settings()

    cleaned = {}
    for k in FLOAT_KEYS:
        if k not in payload:
            return False, f"Відсутній параметр: {k}", load_voltage_settings()
        try:
            val = round(float(payload[k]), 1)
        except (TypeError, ValueError):
            return False, f"Некоректне числове значення для {k}", load_voltage_settings()

        if val < 100.0 or val > 270.0:
            return False, "Значення напруги мають бути в межах від 100 до 270 В", load_voltage_settings()
        cleaned[k] = val

    for k in INT_KEYS:
        if k not in payload:
            return False, f"Відсутній параметр: {k}", load_voltage_settings()
        try:
            val = int(round(float(payload[k])))
        except (TypeError, ValueError):
            return False, f"Некоректне значення для {k}", load_voltage_settings()

        if val < 0 or val > 100:
            return False, "Відсоткові значення мають бути в межах від 0 до 100%", load_voltage_settings()
        cleaned[k] = val

    if cleaned["min_reserve_pct"] >= cleaned["max_reserve_pct"]:
        return False, "Мінімальний рівень резерву має бути меншим за максимальний", load_voltage_settings()

    with _settings_lock:
        try:
            os.makedirs(os.path.dirname(VOLTAGE_SETTINGS_FILE), exist_ok=True)
            tmp_file = VOLTAGE_SETTINGS_FILE + ".tmp"
            with open(tmp_file, "w", encoding="utf-8") as f:
                json.dump(cleaned, f, indent=2, ensure_ascii=False)
            os.replace(tmp_file, VOLTAGE_SETTINGS_FILE)
            return True, "Параметри автоматизації та сповіщень збережено", cleaned
        except Exception as e:
            return False, f"Помилка запису файлу налаштувань: {e}", load_voltage_settings()
