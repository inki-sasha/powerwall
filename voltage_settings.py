import json
import os
import threading

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
VOLTAGE_SETTINGS_FILE = os.getenv(
    "VOLTAGE_SETTINGS_FILE",
    os.path.join(BASE_DIR, "voltage_settings.json")
)

DEFAULT_VOLTAGE_SETTINGS = {
    "charge_stop_v": 190.0,
    "charge_start_v": 200.0,
    "offgrid_enter_v": 175.0,
    "offgrid_exit_v": 195.0
}

_lock = threading.Lock()


def load_voltage_settings():
    """Повертає 4 пороги напруги з JSON-файлу (або значення за замовчуванням)."""
    with _lock:
        result = dict(DEFAULT_VOLTAGE_SETTINGS)
        if os.path.exists(VOLTAGE_SETTINGS_FILE):
            try:
                with open(VOLTAGE_SETTINGS_FILE, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    for key in DEFAULT_VOLTAGE_SETTINGS:
                        if key in raw and raw[key] is not None:
                            result[key] = round(float(raw[key]), 1)
            except Exception:
                pass
        return result


def save_voltage_settings(payload):
    """Валідує та атомарно зберігає 4 пороги напруги у JSON-файл."""
    if not isinstance(payload, dict):
        return False, "Некоректний формат даних", load_voltage_settings()

    current = load_voltage_settings()
    updated = dict(current)

    for key in DEFAULT_VOLTAGE_SETTINGS:
        if key not in payload:
            return False, f"Відсутній параметр {key}", current
        try:
            val = round(float(payload[key]), 1)
        except (TypeError, ValueError):
            return False, f"Некоректне число для {key}", current
        if val < 100.0 or val > 270.0:
            return False, "Напруга має бути в межах від 100 до 270 В", current
        updated[key] = val

    with _lock:
        try:
            tmp_path = VOLTAGE_SETTINGS_FILE + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(updated, f, ensure_ascii=False, indent=2)
            os.replace(tmp_path, VOLTAGE_SETTINGS_FILE)
            return True, "Параметри напруги збережено у файл", updated
        except Exception as e:
            return False, f"Помилка запису файлу: {e}", current
