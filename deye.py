from pysolarmanv5 import PySolarmanV5

modbus = PySolarmanV5(
    "192.168.21.11", 
    1292548576, # замініть на 10-значний S/N вашого логера
    port=8899, 
    mb_slave_id=1, 
    verbose=False
)

# Зчитування, наприклад, регістрів 0..10
#print(modbus.read_holding_registers(register_addr=0, quantity=10))

def to_signed(val):
    return val - 65536 if val > 32767 else val

# Читаємо блок регістрів 150..191 за один запит
regs = modbus.read_holding_registers(register_addr=150, quantity=42)

grid_v = regs[150 - 150] * 0.1
grid_w = to_signed(regs[169 - 150])
load_w = regs[178 - 150]
bat_v = regs[183 - 150] * 0.01
bat_soc = regs[184 - 150]
bat_w = to_signed(regs[190 - 150])

print(f"Мережа: {grid_v:.1f} В ({grid_w} Вт) | Навантаження: {load_w} Вт")
print(f"Батарея: {bat_soc}% ({bat_v:.2f} В, {bat_w} Вт)")
