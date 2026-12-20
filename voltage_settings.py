import json
import os
import threading

VOLTAGE_SETTINGS_FILE = os.getenv("VOLTAGE_SETTINGS_FILE", "/home/sasha/powerwall/voltage_settings.json")

DEFAULT_VOLTAGE_SETTINGS = {
    "charge_stop_v": 190.0,
    "charge_start_v": 200.0,
    "offgrid_enter_v": 175.0,
    "offgrid_exit_v": 195.0,
    "min_reserve_pct": 20,
    "max_reserve_pct": 95
}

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
                            if k in ("min_reserve_pct", "max_reserve_pct"):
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
    float_keys = ("charge_stop_v", "charge_start_v", "offgrid_enter_v", "offgrid_exit_v")
    for k in float_keys:
        if k not in payload:
            return False, f"Відсутній параметр: {k}", load_voltage_settings()
        try:
            val = round(float(payload[k]), 1)
        except (TypeError, ValueError):
            return False, f"Некоректне числове значення для {k}", load_voltage_settings()

        if val < 100.0 or val > 270.0:
            return False, "Значення напруги мають бути в межах від 100 до 270 В", load_voltage_settings()
        cleaned[k] = val

    for k in ("min_reserve_pct", "max_reserve_pct"):
        if k not in payload:
            return False, f"Відсутній параметр: {k}", load_voltage_settings()
        try:
            val = int(round(float(payload[k])))
        except (TypeError, ValueError):
            return False, f"Некоректне значення для {k}", load_voltage_settings()

        if val < 0 or val > 100:
            return False, "Рівень резерву має бути в межах від 0 до 100%", load_voltage_settings()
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
            return True, "Параметри автоматизації збережено", cleaned
        except Exception as e:
            return False, f"Помилка запису файлу налаштувань: {e}", load_voltage_settings()
