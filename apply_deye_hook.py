import os

target = "powerwall_service.py"
if not os.path.exists(target):
    raise SystemExit("Файл powerwall_service.py не знайдено у поточній директорії!")

with open(target, "r", encoding="utf-8") as f:
    src = f.read()

if "deye_automation" in src:
    print("Хук deye_automation вже підключено у powerwall_service.py")
else:
    import_line = "from deye_automation import deye_automation\n"
    if "from deye_service import" in src:
        src = src.replace("from deye_service import", import_line + "from deye_service import", 1)
    else:
        src = import_line + src

    marker = "deye_data = get_deye_data()"
    hook_code = """deye_data = get_deye_data()
            try:
                from deye_service import set_deye_grid_charge_current
                deye_automation.step(deye_data, set_deye_grid_charge_current, send_telegram)
            except Exception:
                pass"""

    if marker in src:
        src = src.replace(marker, hook_code, 1)
    else:
        raise SystemExit("Не знайдено точку підключення 'deye_data = get_deye_data()' у powerwall_service.py")

    with open(target, "w", encoding="utf-8") as f:
        f.write(src)
    print("Успішно підключено deye_automation у powerwall_service.py")
