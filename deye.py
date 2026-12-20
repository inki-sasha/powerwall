from pysolarmanv5 import PySolarmanV5, V5FrameError

LOGGER_IP = "192.168.21.11"
LOGGER_SN = 1292548576

def to_signed(val):
    return val - 65536 if val > 32767 else val

def read_deye():
    modbus = None
    try:
        modbus = PySolarmanV5(
            LOGGER_IP,
            LOGGER_SN,
            port=8899,
            mb_slave_id=1,
            socket_timeout=5,
            verbose=False,
        )
        regs = modbus.read_holding_registers(register_addr=150, quantity=42)
        return {
            "grid_v": round(regs[0] * 0.1, 1),
            "grid_w": to_signed(regs[19]),
            "load_w": regs[28],
            "bat_v": round(regs[33] * 0.01, 2),
            "bat_soc": regs[34],
            "bat_w": to_signed(regs[40]),
        }
    except (V5FrameError, TimeoutError, OSError) as e:
        print(f"Помилка зчитування: {e}")
        return None
    finally:
        if modbus:
            modbus.disconnect()

if __name__ == "__main__":
    data = read_deye()
    if data:
        print(f"Мережа: {data['grid_v']} В ({data['grid_w']} Вт) | Навантаження: {data['load_w']} Вт")
        print(f"Батарея: {data['bat_soc']}% ({data['bat_v']} В, {data['bat_w']} Вт)")
