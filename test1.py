import pypowerwall

pw = pypowerwall.Powerwall(
    host="192.168.91.1",
    gw_pwd="HLBYDSHMDA",
    rsa_key_path="tedapi_rsa_private.pem"

#    host="192.168.21.64",
#    password="SHMDA",  # Останні 5 символів пароля з наліпки Gateway
#    email="nosik.s@gmail.com"
)

#pw.set_mode("self_consumption")   # Перемкнути на власне споживання
#pw.set_reserve(93)                # Встановити резерв заряду 50%
pw.set_grid_charging(False)


print(f"Версія прошивки: {pw.version()}")
print(f"Рівень заряду: {pw.level()}%")
#print(f"Потужність (Вт): {pw.power()}")
# 1. Читання поточних параметрів
#print(f"Рівень заряду: {pw.level()}%")
print(f"Поточний режим: {pw.get_mode()}")
print(f"Встановлений резерв: {pw.get_reserve()}%")
print("Потужність (Вт):", pw.power())  # site, battery, load, solar
#print(pw.vitals())
