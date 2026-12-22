import json
import os
import threading

SETTINGS_FILE = os.getenv("VOLTAGE_SETTINGS_FILE", "/home/sasha/powerwall/voltage_settings.json")
_settings_lock = threading.Lock()

DEFAULT_VOLTAGE_SETTINGS = {
    "charge_stop_v": 185.0,
    "charge_start_v": 195.0,
    "fast_charge_start_v": 215.0,
    "fast_charge_stop_v": 205.0,
    "offgrid_enter_v": 170.0,
    "offgrid_exit_v": 180.0,
    "min_reserve_pct": 20,
    "max_reserve_pct": 98,
    "pw_low_bat_pct": int(float(os.getenv("LOW_BATTERY_THRESHOLD", "25"))),
    "deye_low_bat_pct": 20
}


def get_voltage_settings():
    """Повертає актуальні налаштування порогів напруги, лімітів резерву та сповіщень з файлу."""
    with _settings_lock:
        result = dict(DEFAULT_VOLTAGE_SETTINGS)
        if os.path.exists(SETTINGS_FILE):
            try:
                with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    for key in DEFAULT_VOLTAGE_SETTINGS:
                        if key in data and data[key] is not None:
                            if key in ("min_reserve_pct", "max_reserve_pct", "pw_low_bat_pct", "deye_low_bat_pct"):
                                result[key] = int(round(float(data[key])))
                            else:
                                result[key] = round(float(data[key]), 1)
            except Exception:
                pass
        return result


load_voltage_settings = get_voltage_settings


def save_voltage_settings(new_values):
    """Перевіряє та зберігає налаштування у файл JSON атомарно."""
    current = get_voltage_settings()

    float_fields = (
        "charge_stop_v",
        "charge_start_v",
        "fast_charge_start_v",
        "fast_charge_stop_v",
        "offgrid_enter_v",
        "offgrid_exit_v"
    )
    for key in float_fields:
        if key in new_values and new_values[key] != "" and new_values[key] is not None:
            try:
                val = float(str(new_values[key]).replace(",", "."))
            except (TypeError, ValueError):
                raise ValueError(f"Некоректне значення напруги для {key}")
            if val < 100.0 or val > 270.0:
                raise ValueError(f"Значення {key} має бути в межах 100–270 В")
            current[key] = round(val, 1)

    int_fields = ("min_reserve_pct", "max_reserve_pct", "pw_low_bat_pct", "deye_low_bat_pct")
    for key in int_fields:
        if key in new_values and new_values[key] != "" and new_values[key] is not None:
            try:
                val = int(round(float(str(new_values[key]).replace(",", "."))))
            except (TypeError, ValueError):
                raise ValueError(f"Некоректне значення відсотка для {key}")
            if val < 0 or val > 100:
                raise ValueError(f"Значення {key} має бути в межах 0–100%")
            current[key] = val

    if current["min_reserve_pct"] >= current["max_reserve_pct"]:
        raise ValueError("Мінімальний рівень заряду має бути меншим за максимальний")

    with _settings_lock:
        os.makedirs(os.path.dirname(os.path.abspath(SETTINGS_FILE)), exist_ok=True)
        tmp_file = SETTINGS_FILE + ".tmp"
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(current, f, ensure_ascii=False, indent=2)
        os.replace(tmp_file, SETTINGS_FILE)

    return current
