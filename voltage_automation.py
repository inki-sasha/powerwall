import os
import time


class VoltageAutomation:
    """
    Автоматизація керування Tesla Powerwall за напругою фази L1 виключно через set_reserve:
    - Включення заряду батареї: встановлюємо max_reserve_pct.
    - Відключення заряду (очікування): встановлюємо (поточний_заряд - 1%).
    - Перехід в автономний режим (робота від батареї): встановлюємо min_reserve_pct.
    - Вихід з автономного режиму (перехід у мережу без заряду): встановлюємо (поточний_заряд - 1%).
    """

    def __init__(self, pw_client, send_telegram_fn):
        self.pw = pw_client
        self.send_telegram = send_telegram_fn

        self.charge_paused = False
        self.forced_offgrid = False

        self.confirm_ticks = int(os.getenv("AUTO_CONFIRM_TICKS", "2"))
        self.ticks_charge_stop = 0
        self.ticks_charge_start = 0
        self.ticks_offgrid_enter = 0
        self.ticks_offgrid_exit = 0

        self.last_action_ts = 0.0
        self.cooldown_sec = float(os.getenv("AUTO_COOLDOWN_SEC", "15.0"))

    def _call_set_reserve(self, target_reserve):
        target = int(max(0, min(100, round(target_reserve))))
        if hasattr(self.pw, "set_reserve"):
            self.pw.set_reserve(target)
            return target
        if hasattr(self.pw, "tedapi") and self.pw.tedapi and hasattr(self.pw.tedapi, "set_reserve"):
            self.pw.tedapi.set_reserve(target)
            return target
        raise RuntimeError("Метод set_reserve недоступний у pypowerwall")

    def get_state(self):
        return {
            "charge_paused": self.charge_paused,
            "forced_offgrid": self.forced_offgrid
        }

    def step(self, v_l1, level, current_reserve, settings):
        """Викликається кожні 5 секунд із фонового потоку Powerwall."""
        if v_l1 is None or level is None:
            return

        now = time.monotonic()
        if (now - self.last_action_ts) < self.cooldown_sec:
            return

        charge_stop_v = float(settings.get("charge_stop_v", 190.0))
        charge_start_v = float(settings.get("charge_start_v", 200.0))
        offgrid_enter_v = float(settings.get("offgrid_enter_v", 175.0))
        offgrid_exit_v = float(settings.get("offgrid_exit_v", 195.0))
        min_res = int(settings.get("min_reserve_pct", 20))
        max_res = int(settings.get("max_reserve_pct", 95))

        curr_res = int(round(current_reserve)) if current_reserve is not None else max_res
        standby_res = max(0, min(100, int(round(level)) - 1))

        # --- ПРІОРИТЕТ 1: Автономний режим (робота від батареї) через min_reserve_pct ---
        if not self.forced_offgrid:
            if 50.0 < v_l1 < offgrid_enter_v:
                self.ticks_offgrid_enter += 1
                self.ticks_offgrid_exit = 0
                if self.ticks_offgrid_enter >= self.confirm_ticks:
                    self.ticks_offgrid_enter = 0
                    try:
                        applied = self._call_set_reserve(min_res)
                        self.forced_offgrid = True
                        self.charge_paused = True
                        self.last_action_ts = now
                        self.send_telegram(
                            f"🔋 <b>Автоматика: перехід в автономний режим (від АКБ)</b>\n"
                            f"⚡ Напруга L1: <b>{v_l1} В</b> (поріг &lt; {offgrid_enter_v} В)\n"
                            f"📉 Резерв встановлено на мінімум: <b>{applied}%</b>"
                        )
                        return
                    except Exception as e:
                        self.send_telegram(f"⚠️ Помилка переходу в автономний режим: {e}")
            else:
                self.ticks_offgrid_enter = 0
        else:
            if v_l1 >= offgrid_exit_v:
                self.ticks_offgrid_exit += 1
                self.ticks_offgrid_enter = 0
                if self.ticks_offgrid_exit >= self.confirm_ticks:
                    self.ticks_offgrid_exit = 0
                    try:
                        # Виходимо з автономного режиму в режим очікування (заряд - 1%)
                        applied = self._call_set_reserve(standby_res)
                        self.forced_offgrid = False
                        self.charge_paused = True
                        self.last_action_ts = now
                        self.send_telegram(
                            f"🔌 <b>Автоматика: вихід з автономного режиму (очікування)</b>\n"
                            f"⚡ Напруга L1 відновилась: <b>{v_l1} В</b> (поріг ≥ {offgrid_exit_v} В)\n"
                            f"📊 Резерв встановлено на <b>{applied}%</b> (заряд {round(level, 1)}% - 1%)"
                        )
                        return
                    except Exception as e:
                        self.send_telegram(f"⚠️ Помилка виходу з автономного режиму: {e}")
            else:
                self.ticks_offgrid_exit = 0

        # Якщо зараз активний примусовий автономний режим (низька напруга L1), заряд не вмикаємо
        if self.forced_offgrid:
            return

        # --- ПРІОРИТЕТ 2: Відключення / включення заряду батареї ---
        if not self.charge_paused:
            if 50.0 < v_l1 < charge_stop_v:
                self.ticks_charge_stop += 1
                self.ticks_charge_start = 0
                if self.ticks_charge_stop >= self.confirm_ticks:
                    self.ticks_charge_stop = 0
                    if curr_res > standby_res:
                        try:
                            applied = self._call_set_reserve(standby_res)
                            self.charge_paused = True
                            self.last_action_ts = now
                            self.send_telegram(
                                f"⏸ <b>Автоматика: заряд батареї призупинено</b>\n"
                                f"⚡ Напруга L1: <b>{v_l1} В</b> (поріг &lt; {charge_stop_v} В)\n"
                                f"📉 Резерв знижено до <b>{applied}%</b> (заряд {round(level, 1)}% - 1%)"
                            )
                        except Exception as e:
                            self.send_telegram(f"⚠️ Помилка зниження резерву: {e}")
            else:
                self.ticks_charge_stop = 0
        else:
            if v_l1 >= charge_start_v:
                self.ticks_charge_start += 1
                self.ticks_charge_stop = 0
                if self.ticks_charge_start >= self.confirm_ticks:
                    self.ticks_charge_start = 0
                    try:
                        applied = self._call_set_reserve(max_res)
                        self.charge_paused = False
                        self.last_action_ts = now
                        self.send_telegram(
                            f"▶️ <b>Автоматика: заряд батареї увімкнено</b>\n"
                            f"⚡ Напруга L1: <b>{v_l1} В</b> (поріг ≥ {charge_start_v} В)\n"
                            f"📈 Резерв піднято до максимуму: <b>{applied}%</b>"
                        )
                    except Exception as e:
                        self.send_telegram(f"⚠️ Помилка відновлення резерву: {e}")
            else:
                self.ticks_charge_start = 0
