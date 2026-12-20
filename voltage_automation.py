import os
import time


class VoltageAutomation:
    """
    Автоматизація керування Tesla Powerwall за напругою фази L1:
    1. Відключення/включення заряду батареї через встановлення ліміту резерву на 1% нижче поточного заряду (set_reserve).
    2. Перехід в автономний режим / повернення до мережі через TEDAPI (go_offgrid / set_grid_status).
    """

    def __init__(self, pw_client, send_telegram_fn):
        self.pw = pw_client
        self.send_telegram = send_telegram_fn

        self.charge_paused = False
        self.saved_reserve = None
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
            return True
        if hasattr(self.pw, "tedapi") and self.pw.tedapi and hasattr(self.pw.tedapi, "set_reserve"):
            self.pw.tedapi.set_reserve(target)
            return True
        raise RuntimeError("Метод set_reserve недоступний у pypowerwall")

    def _call_set_offgrid(self, go_offgrid_flag):
        status_str = "SystemGridDisconnected" if go_offgrid_flag else "SystemGridConnected"
        if hasattr(self.pw, "set_grid_status"):
            self.pw.set_grid_status(status_str)
            return True

        if go_offgrid_flag and hasattr(self.pw, "go_offgrid"):
            self.pw.go_offgrid()
            return True
        if not go_offgrid_flag and hasattr(self.pw, "go_ongrid"):
            self.pw.go_ongrid()
            return True

        ted = getattr(self.pw, "tedapi", None)
        if ted is not None:
            if hasattr(ted, "set_grid_status"):
                ted.set_grid_status(status_str)
                return True
            if go_offgrid_flag and hasattr(ted, "go_offgrid"):
                ted.go_offgrid()
                return True
            if not go_offgrid_flag and hasattr(ted, "go_ongrid"):
                ted.go_ongrid()
                return True

        raise RuntimeError("Методи go_offgrid / set_grid_status недоступні у поточній версії pypowerwall")

    def get_state(self):
        return {
            "charge_paused": self.charge_paused,
            "saved_reserve": self.saved_reserve,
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

        # --- ПРІОРИТЕТ 1: Перехід в автономний режим / вихід з нього ---
        if not self.forced_offgrid:
            if 50.0 < v_l1 < offgrid_enter_v:
                self.ticks_offgrid_enter += 1
                self.ticks_offgrid_exit = 0
                if self.ticks_offgrid_enter >= self.confirm_ticks:
                    self.ticks_offgrid_enter = 0
                    try:
                        self._call_set_offgrid(True)
                        self.forced_offgrid = True
                        self.last_action_ts = now
                        self.send_telegram(
                            f"🔌 <b>Автоматика: перехід в автономний режим</b>\n"
                            f"⚡ Напруга L1: <b>{v_l1} В</b> (поріг &lt; {offgrid_enter_v} В)\n"
                            f"🔋 Заряд Powerwall: <b>{round(level, 1)}%</b>"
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
                        self._call_set_offgrid(False)
                        self.forced_offgrid = False
                        self.last_action_ts = now
                        self.send_telegram(
                            f"🟢 <b>Автоматика: вихід з автономного режиму</b>\n"
                            f"⚡ Напруга L1 відновилась: <b>{v_l1} В</b> (поріг ≥ {offgrid_exit_v} В)\n"
                            f"🔋 Заряд Powerwall: <b>{round(level, 1)}%</b>"
                        )
                        return
                    except Exception as e:
                        self.send_telegram(f"⚠️ Помилка виходу з автономного режиму: {e}")
            else:
                self.ticks_offgrid_exit = 0

        # --- ПРІОРИТЕТ 2: Відключення / включення заряду батареї через ліміт резерву (-1%) ---
        if not self.charge_paused:
            if 50.0 < v_l1 < charge_stop_v:
                self.ticks_charge_stop += 1
                self.ticks_charge_start = 0
                if self.ticks_charge_stop >= self.confirm_ticks:
                    self.ticks_charge_stop = 0
                    orig_res = int(round(current_reserve)) if current_reserve is not None else 100
                    # Знижуємо резерв на 1% нижче поточного заряду батареї (не нижче 0%)
                    stop_res = max(0, int(round(level)) - 1)
                    if orig_res > stop_res:
                        try:
                            self._call_set_reserve(stop_res)
                            self.saved_reserve = orig_res
                            self.charge_paused = True
                            self.last_action_ts = now
                            self.send_telegram(
                                f"⏸ <b>Автоматика: заряд батареї призупинено</b>\n"
                                f"⚡ Напруга L1: <b>{v_l1} В</b> (поріг &lt; {charge_stop_v} В)\n"
                                f"📉 Резерв знижено: <b>{orig_res}% → {stop_res}%</b>"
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
                    restore_res = self.saved_reserve if self.saved_reserve is not None else 90
                    try:
                        self._call_set_reserve(restore_res)
                        self.charge_paused = False
                        self.saved_reserve = None
                        self.last_action_ts = now
                        self.send_telegram(
                            f"▶️ <b>Автоматика: заряд батареї відновлено</b>\n"
                            f"⚡ Напруга L1: <b>{v_l1} В</b> (поріг ≥ {charge_start_v} В)\n"
                            f"📈 Резерв повернуто до <b>{restore_res}%</b>"
                        )
                    except Exception as e:
                        self.send_telegram(f"⚠️ Помилка відновлення резерву: {e}")
            else:
                self.ticks_charge_start = 0
