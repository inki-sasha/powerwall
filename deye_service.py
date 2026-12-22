import os
import threading
import time
from pysolarmanv5 import PySolarmanV5

DEYE_ENABLED = os.getenv("DEYE_ENABLED", "true").strip().lower() in ("1", "true", "yes", "on")
DEYE_IP = os.getenv("DEYE_IP", "192.168.21.11").strip()
DEYE_SN = int(os.getenv("DEYE_SN", "1292548576"))
DEYE_PORT = int(os.getenv("DEYE_PORT", "8899"))
DEYE_SLAVE_ID = int(os.getenv("DEYE_SLAVE_ID", "1"))
DEYE_POLL_INTERVAL = float(os.getenv("DEYE_POLL_INTERVAL", "5.0"))

deye_lock = threading.Lock()
_worker_started = False
_worker_lock = threading.Lock()

deye_state = {
    "enabled": DEYE_ENABLED,
    "online": False,
    "soc": "—",
    "soc_num": 0,
    "bat_v": "—",
    "bat_w": "—",
    "bat_status": "Вимкнено (DEYE_ENABLED=false)" if not DEYE_ENABLED else "Очікування даних...",
    "bat_class": "",
    "grid_v": "—",
    "grid_w": "—",
    "load_w": "—",
    "soc_raw": None,
    "load_raw": None
}


def to_signed(val):
    return val - 65536 if val > 32767 else val


def poll_deye():
    """Зчитує показники інвертора Deye по протоколу Solarman V5 та оновлює кеш."""
    if not DEYE_ENABLED:
        return

    modbus = None
    try:
        modbus = PySolarmanV5(
            DEYE_IP,
            DEYE_SN,
            port=DEYE_PORT,
            mb_slave_id=DEYE_SLAVE_ID,
            socket_timeout=4,
            verbose=False
        )
        regs = modbus.read_holding_registers(register_addr=150, quantity=42)

        grid_v = round(regs[0] * 0.1, 1)
        grid_w = to_signed(regs[19])
        load_w = regs[28]
        bat_v = round(regs[33] * 0.01, 2)
        bat_soc = regs[34]
        bat_w = to_signed(regs[40])

        if bat_w < -20:
            bat_status = "Заряджається"
            bat_class = "status-blue"
        elif bat_w > 20:
            bat_status = "Розряджається"
            bat_class = "status-orange"
        else:
            bat_status = "Очікування"
            bat_class = ""

        soc_clean = max(0, min(100, int(bat_soc)))

        with deye_lock:
            deye_state.update({
                "enabled": True,
                "online": True,
                "soc": f"{soc_clean}",
                "soc_num": soc_clean,
                "bat_v": f"{bat_v:.2f}",
                "bat_w": f"{abs(bat_w)}",
                "bat_status": bat_status,
                "bat_class": bat_class,
                "grid_v": f"{grid_v:.1f}",
                "grid_w": f"{grid_w}",
                "load_w": f"{load_w}",
                "soc_raw": soc_clean,
                "load_raw": int(load_w)
            })
    except Exception:
        with deye_lock:
            deye_state["enabled"] = True
            deye_state["online"] = False
            deye_state["bat_status"] = "Немає зв'язку з логером"
            deye_state["bat_class"] = "status-red"
            deye_state["soc_raw"] = None
            deye_state["load_raw"] = None
    finally:
        if modbus:
            try:
                modbus.disconnect()
            except Exception:
                pass


def get_deye_snapshot():
    with deye_lock:
        return dict(deye_state)


def _deye_worker():
    while True:
        started_at = time.monotonic()
        poll_deye()
        elapsed = time.monotonic() - started_at
        sleep_time = max(0.5, DEYE_POLL_INTERVAL - elapsed)
        time.sleep(sleep_time)


def start_deye_worker():
    global _worker_started
    if not DEYE_ENABLED:
        return
    with _worker_lock:
        if _worker_started:
            return
        t = threading.Thread(target=_deye_worker, name="DeyePoller", daemon=True)
        t.start()
        _worker_started = True
