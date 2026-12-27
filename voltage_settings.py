import json
import os
import tempfile
import threading
from typing import Dict, Any

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SETTINGS_FILE = os.path.join(BASE_DIR, "voltage_settings.json")
_lock = threading.Lock()


def _default_pw_low_bat() -> int:
    try:
        return int(float(os.getenv("LOW_BATTERY_THRESHOLD", "25")))
    except Exception:
        return 25


DEFAULTS: Dict[str, Any] = {
    "charge_stop_v": 185.0,
    "charge_start_v": 195.0,
    "offgrid_enter_v": 170.0,
    "offgrid_exit_v": 180.0,
    "fast_charge_start_v": 215.0,
    "fast_charge_stop_v": 205.0,
    "min_reserve_pct": 20,
    "max_reserve_pct": 95,
    "pw_low_bat_pct": _default_pw_low_bat(),
    "deye_low_bat_pct": 20,
    "discharge_report_interval_min": 30,
    "deye_high_v": 210.0,
    "deye_low_v": 195.0,
    "deye_max_charge_a": 40,
    "deye_min_charge_a": 10,
    "deye_max_charge_soc": 94,
}


def _sanitize(raw: Dict[str, Any]) -> Dict[str, Any]:
    res = dict(DEFAULTS)
    if not isinstance(raw, dict):
        return res

    float_keys = (
        "charge_stop_v",
        "charge_start_v",
        "offgrid_enter_v",
        "offgrid_exit_v",
        "fast_charge_start_v",
        "fast_charge_stop_v",
        "deye_high_v",
        "deye_low_v",
    )
    for k in float_keys:
        if k in raw and raw[k] is not None:
            try:
                val = float(raw[k])
                if 100.0 <= val <= 270.0:
                    res[k] = round(val, 1)
            except (ValueError, TypeError):
                pass

    int_pct_keys = ("min_reserve_pct", "max_reserve_pct", "pw_low_bat_pct", "deye_low_bat_pct")
    for k in int_pct_keys:
        if k in raw and raw[k] is not None:
            try:
                val = int(round(float(raw[k])))
                if 0 <= val <= 100:
                    res[k] = val
            except (ValueError, TypeError):
                pass

    if res["min_reserve_pct"] > res["max_reserve_pct"]:
        res["min_reserve_pct"] = res["max_reserve_pct"]

    for k in ("deye_max_charge_a", "deye_min_charge_a"):
        if k in raw and raw[k] is not None:
            try:
                val = int(round(float(raw[k])))
                if 0 <= val <= 185:
                    res[k] = val
            except (ValueError, TypeError):
                pass

    if res["deye_min_charge_a"] > res["deye_max_charge_a"]:
        res["deye_min_charge_a"] = res["deye_max_charge_a"]

    if "deye_max_charge_soc" in raw and raw["deye_max_charge_soc"] is not None:
        try:
            val = int(round(float(raw["deye_max_charge_soc"])))
            if 50 <= val <= 100:
                res["deye_max_charge_soc"] = val
        except (ValueError, TypeError):
            pass

    if "discharge_report_interval_min" in raw and raw["discharge_report_interval_min"] is not None:
        try:
            val = int(round(float(raw["discharge_report_interval_min"])))
            if 0 <= val <= 720:
                res["discharge_report_interval_min"] = val
        except (ValueError, TypeError):
            pass

    return res


def get_voltage_settings() -> Dict[str, Any]:
    with _lock:
        if not os.path.exists(SETTINGS_FILE):
            return dict(DEFAULTS)
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            return _sanitize(data)
        except Exception:
            return dict(DEFAULTS)


load_voltage_settings = get_voltage_settings


def save_voltage_settings(payload: Dict[str, Any]) -> Dict[str, Any]:
    with _lock:
        current = {}
        if os.path.exists(SETTINGS_FILE):
            try:
                with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                    current = json.load(f)
            except Exception:
                current = {}
        merged = dict(current)
        if isinstance(payload, dict):
            merged.update(payload)
        clean = _sanitize(merged)

        fd, tmp_path = tempfile.mkstemp(dir=BASE_DIR, prefix=".vset_", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as tf:
                json.dump(clean, tf, ensure_ascii=False, indent=2)
            os.replace(tmp_path, SETTINGS_FILE)
        finally:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
        return clean
