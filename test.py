import pypowerwall

pw = pypowerwall.Powerwall(
    host="192.168.21.64",
    password="SHMDA",  # Останні 5 символів пароля з наліпки Gateway
    email="nosik.s@gmail.com"
)

print(f"Версія прошивки: {pw.version()}")
print(f"Рівень заряду: {pw.level()}%")
print(f"Потужність (Вт): {pw.power()}")
print(pw.vitals())
