import pypowerwall

# Повний пароль від Wi-Fi точки доступу TEG-xxx (з наліпки всередині дверцят)
#GW_PASSWORD = "UMWTADYNAW"
GW_PASSWORD = "HLBYDSHMDA"

# Підключення в режимі TEDAPI до внутрішньої IP шлюзу
pw = pypowerwall.Powerwall(
    host="192.168.91.1",
    password="",
    email="",
    gw_pwd=GW_PASSWORD
)

# Отримання відсотка заряду
#soe = pw.level()
#print(f"Рівень заряду Powerwall: {soe}%")
#print(pw.power())       # {site, solar, battery, load} in watts
#print(pw.level())       # Battery percentage
#print(pw.grid_status()) # Grid connection status

#print(f"Рівень заряду Powerwall: {pw.level()}%")       # Battery percentage
#print(pw.power())       # {site, solar, battery, load} in watts
#print(pw.solar())       # Solar power in watts
#print(pw.battery())     # Battery power in watts
#print(pw.grid())        # Grid power in watts
#print(pw.load())        # Load power in watts
#print(pw.version())     # Firmware version
print(pw.vitals())      # Per-device vitals (PVAC, PVS, TEPOD, PINV, etc.)
#print(pw.strings())     # Solar string data
#print(pw.alerts())      # Active device alerts
#print(pw.network_status())  # Gateway Wi-Fi / Ethernet / cellular status and signal strength

#pw.set_reserve(50)

print(f"Рівень заряду: {pw.level()}%")
print(f"Поточний режим: {pw.get_mode()}")
print(f"Встановлений резерв: {pw.get_reserve()}%")
print("Потужність  (Вт):", pw.power()) #{site, battery, load, solar}
