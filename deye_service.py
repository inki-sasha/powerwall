import os
import time
import threading
from dotenv import load_dotenv
from pysolarmanv5 import PySolarmanV5

load_dotenv()

DEYE_ENABLED = os.getenv("DEYE_ENABLED", "true").strip().lower() in ("1", "true", "yes", "on")
DEYE_IP = os.getenv("DEYE_IP", "192.168.21.11").strip()
DEYE_SERIAL = int(os.getenv("DEYE_SERIAL", "1292548576"))
DEYE_SLAVE_ID = int(os.getenv("DEYE_SLAVE_ID", "1"))
DEYE_PORT = int(os.getenv("DEYE_PORT", "8899"))
DEYE_CHARGE_REG = int(os.getenv("DEYE_CHARGE_REG", "230"))

_io_lock = threading.Lock()
_state_lock = threading.Lock()
_worker_started = False

_deye_state = {
    "online": False, "soc": None, "battery_v": None, "battery_a": None,
    "battery_w": None, "grid_v": None, "grid_w": None, "load_w": None,
    "grid_charge_limit_a": None, "last_ok_ts": 0.0, "error": None,
}

def _to_signed16(val):
    return None if val is None else (val - 65536 if val >= 32768 else val)

def _read_registers_once():
    modbus = PySolarmanV5(DEYE_IP, DEYE_SERIAL, port=DEYE_PORT, mb_slave_id=DEYE_SLAVE_ID, verbose=False, socket_timeout=4)
    try:
        regs = modbus.read_holding_registers(register_addr=150, quantity=46)
        cfg = modbus.read_holding_registers(register_addr=DEYE_CHARGE_REG, quantity=1)
        if not regs or len(regs) < 46:
            return None
        return {
            "online": True, "soc": float(regs[34]), "soc_num": int(regs[34]), "battery_soc": float(regs[34]), "level": float(regs[34]), "battery_v": round(regs[33] * 0.01, 2), "bat_v": round(regs[33] * 0.01, 2),
            "battery_a": round(_to_signed16(regs[41]) * 0.01, 2), "bat_a": round(_to_signed16(regs[41]) * 0.01, 2), "battery_w": _to_signed16(regs[40]), "bat_w": _to_signed16(regs[40]),
            "grid_v": round(regs[0] * 0.1, 1), "grid_w": _to_signed16(regs[19]),
            "load_w": _to_signed16(regs[28]), "grid_charge_limit_a": int(cfg[0]) if cfg else None,
            "last_ok_ts": time.time(), "error": None,
        }
    finally:
        try: modbus.disconnect()
        except Exception: pass

def set_deye_grid_charge_current(amps: int) -> bool:
    if not DEYE_ENABLED: return False
    target_a = max(0, min(185, int(amps)))
    with _io_lock:
        modbus = PySolarmanV5(DEYE_IP, DEYE_SERIAL, port=DEYE_PORT, mb_slave_id=DEYE_SLAVE_ID, verbose=False, socket_timeout=5)
        try:
            modbus.write_multiple_holding_registers(register_addr=DEYE_CHARGE_REG, values=[target_a])
            with _state_lock: _deye_state["grid_charge_limit_a"] = target_a
            return True
        except Exception as e:
            print(f"[DEYE] Write error: {e}", flush=True)
            return False
        finally:
            try: modbus.disconnect()
            except Exception: pass

def _deye_poll_loop():
    while True:
        if DEYE_ENABLED:
            try:
                with _io_lock: data = _read_registers_once()
                if data:
                    with _state_lock: _deye_state.update(data)
            except Exception as e:
                print(f"[DEYE] Poll error: {e}", flush=True)
                with _state_lock:
                    if time.time() - _deye_state.get("last_ok_ts", 0) > 20: _deye_state["online"] = False
                    _deye_state["error"] = str(e)
        time.sleep(5)

def start_deye_worker():
    global _worker_started
    if not _worker_started and DEYE_ENABLED:
        _worker_started = True
        threading.Thread(target=_deye_poll_loop, daemon=True, name="deye-poller").start()

def get_deye_snapshot() -> dict:
    with _state_lock: return dict(_deye_state)

get_deye_data = get_deye_snapshot
