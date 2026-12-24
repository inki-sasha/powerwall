import logging
import os
import time

logger = logging.getLogger("voltage_auto")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("[AUTO] %(asctime)s | %(message)s", datefmt="%H:%M:%S"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


def _is_debug_enabled():
    return os.getenv("AUTO_DEBUG_LOG", "false").strip().lower() in ("1", "true", "yes", "on")


class VoltageAutomation:
    """
    Автоматизація керування Tesla Powerwall за напругою фази L1:
    - Звичайний заряд (~1.85 кВт): режим self_consumption + резерв max_reserve_pct.
    - Швидкий заряд (~3.7 кВт): режим backup + резерв max_reserve_pct при напрузі >= fast_charge_start_v.
    - Відключення заряду (очікування): режим self_consumption + резерв (поточний_заряд - 1%).
    - Перехід в автономний режим (робота від батареї): режим self_consumption + резерв min_reserve_pct.
    - Вихід з автономного режиму (перехід у мережу без заряду): режим self_consumption + резерв (поточний_заряд - 1%).
    """

    def __init__(self, pw_client, send_telegram_fn):
        self.pw = pw_client
        self.send_telegram = send_telegram_fn

        self.charge_paused = False
        self.forced_offgrid = False
        self.fast_charge_active = False
        self._state_synced = False

        self.confirm_ticks = int(os.getenv("AUTO_CONFIRM_TICKS", "2"))
        self.ticks_charge_stop = 0
        self.ticks_charge_start = 0
        self.ticks_fast_start = 0
        self.ticks_fast_stop = 0
        self.ticks_offgrid_enter = 0
        self.ticks_offgrid_exit = 0

        self.last_action_ts = 0.0
        self.cooldown_sec = float(os.getenv("AUTO_COOLDOWN_SEC", "15.0"))

    def _log(self, msg):
        if _is_debug_enabled():
            logger.info(msg)

    def _log_error(self, msg):
        if _is_debug_enabled():
            logger.error(msg)

    def _call_set_reserve(self, target_reserve):
        target = int(max(0, min(100, round(target_reserve))))
        if hasattr(self.pw, "set_reserve"):
            self.pw.set_reserve(target)
            return target
        if hasattr(self.pw, "tedapi") and self.pw.tedapi and hasattr(self.pw.tedapi, "set_reserve"):
            self.pw.tedapi.set_reserve(target)
            return target
        raise RuntimeError("Метод set_reserve недоступний у pypowerwall")

    def _call_set_mode(self, mode_name):
        if hasattr(self.pw, "set_mode"):
            self.pw.set_mode(mode_name)
            return mode_name
        if hasattr(self.pw, "tedapi") and self.pw.tedapi and hasattr(self.pw.tedapi, "set_mode"):
            self.pw.tedapi.set_mode(mode_name)
            return mode_name
        raise RuntimeError("Метод set_mode недоступний у pypowerwall")

    def _get_current_mode(self):
        try:
            if hasattr(self.pw, "get_mode"):
                m = self.pw.get_mode()
                if m:
                    return str(m).strip().lower()
        except Exception:
            pass
        return None

    def get_state(self):
        return {
            "charge_paused": self.charge_paused,
            "forced_offgrid": self.forced_offgrid,
            "fast_charge_active": self.fast_charge_active
        }

    def _sync_state_from_gateway(self, curr_res, standby_res, min_res, max_res):
        """Синхронізує внутрішні прапорці з фактичним резервом та режимом шлюзу."""
        curr_mode = self._get_current_mode()
        if not self._state_synced:
            if curr_mode == "backup":
                self.forced_offgrid = False
                self.charge_paused = False
                self.fast_charge_active = True
                self._log(f"SYNC -> Старт у режимі швидкого заряду backup (Res={curr_res}%)")
            elif curr_res <= min_res:
                self.forced_offgrid = True
                self.charge_paused = True
                self.fast_charge_active = False
                self._log(f"SYNC -> Старт у стані Off-Grid (Res={curr_res}% <= min={min_res}%)")
            elif curr_res <= standby_res and curr_res < max_res:
                self.forced_offgrid = False
                self.charge_paused = True
                self.fast_charge_active = False
                self._log(f"SYNC -> Старт у стані очікування/паузи заряду (Res={curr_res}%, stby={standby_res}%)")
            else:
                self.forced_offgrid = False
                self.charge_paused = False
                self.fast_charge_active = False
                self._log(f"SYNC -> Старт у штатному режимі self_consumption (Res={curr_res}%, max={max_res}%)")
            self._state_synced = True
            return

        if curr_res >= max_res and (self.forced_offgrid or self.charge_paused):
            self._log(f"SYNC -> Ручне відновлення резерву до {curr_res}% >= {max_res}%, скидаємо прапорці")
            self.forced_offgrid = False
            self.charge_paused = False
            self.ticks_offgrid_enter = 0
            self.ticks_offgrid_exit = 0
            self.ticks_charge_stop = 0
            self.ticks_charge_start = 0

    def step(self, v_l1, level, current_reserve, settings):
        """Викликається кожні 5 секунд із фонового потоку Powerwall."""
        if v_l1 is None or level is None:
            self._log(f"SKIP: v_l1={v_l1}, level={level}")
            return

        charge_stop_v = float(settings.get("charge_stop_v", 185.0))
        charge_start_v = float(settings.get("charge_start_v", 195.0))
        fast_charge_start_v = float(settings.get("fast_charge_start_v", 215.0))
        fast_charge_stop_v = float(settings.get("fast_charge_stop_v", 205.0))
        offgrid_enter_v = float(settings.get("offgrid_enter_v", 170.0))
        offgrid_exit_v = float(settings.get("offgrid_exit_v", 180.0))
        min_res = int(settings.get("min_reserve_pct", 20))
        max_res = int(settings.get("max_reserve_pct", 98))

        curr_res = int(round(current_reserve)) if current_reserve is not None else max_res
        standby_res = max(0, min(100, int(round(level)) - 1))

        self._sync_state_from_gateway(curr_res, standby_res, min_res, max_res)

        now = time.monotonic()
        cd_left = max(0.0, self.cooldown_sec - (now - self.last_action_ts))

        self._log(
            f"L1={v_l1}V | SOC={round(level, 1)}% | Res={curr_res}% (stby={standby_res}%) | "
            f"State(og={self.forced_offgrid}, paused={self.charge_paused}, fast={self.fast_charge_active}, cd={cd_left:.0f}s) | "
            f"Ticks(og_in={self.ticks_offgrid_enter}, og_out={self.ticks_offgrid_exit}, "
            f"chg_stop={self.ticks_charge_stop}, chg_start={self.ticks_charge_start}, "
            f"fast_in={self.ticks_fast_start}, fast_out={self.ticks_fast_stop}) | "
            f"Cfg: og({offgrid_enter_v}/{offgrid_exit_v}), chg({charge_stop_v}/{charge_start_v}), "
            f"fast({fast_charge_stop_v}/{fast_charge_start_v}), lim({min_res}/{max_res})"
        )

        if cd_left > 0:
            return

        # --- ПРІОРИТЕТ 1: Автономний режим (робота від батареї) через min_reserve_pct ---
        if not self.forced_offgrid:
            if 50.0 < v_l1 < offgrid_enter_v:
                self.ticks_offgrid_enter += 1
                self.ticks_offgrid_exit = 0
                if self.ticks_offgrid_enter >= self.confirm_ticks:
                    self.ticks_offgrid_enter = 0
                    try:
                        self._log(f"ACTION -> Вхід в Off-Grid: self_consumption + резерв {min_res}% (було {curr_res}%)")
                        if self.fast_charge_active:
                            self._call_set_mode("self_consumption")
                        applied = self._call_set_reserve(min_res)
                        self.forced_offgrid = True
                        self.charge_paused = True
                        self.fast_charge_active = False
                        self.last_action_ts = now
                        self.send_telegram(
                            f"🔋 <b>Автоматика: перехід в автономний режим (від АКБ)</b>\n"
                            f"⚡ Напруга L1: <b>{v_l1} В</b> (поріг &lt; {offgrid_enter_v} В)\n"
                            f"📉 Резерв встановлено на мінімум: <b>{applied}%</b>"
                        )
                        return
                    except Exception as e:
                        self._log_error(f"ERROR -> Вхід в Off-Grid: {e}")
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
                        self._log(f"ACTION -> Вихід з Off-Grid в очікування: ставимо резерв {standby_res}% (було {curr_res}%)")
                        self._call_set_mode("self_consumption")
                        applied = self._call_set_reserve(standby_res)
                        self.forced_offgrid = False
                        self.charge_paused = True
                        self.fast_charge_active = False
                        self.last_action_ts = now
                        self.send_telegram(
                            f"🔌 <b>Автоматика: вихід з автономного режиму (очікування)</b>\n"
                            f"⚡ Напруга L1 відновилась: <b>{v_l1} В</b> (поріг ≥ {offgrid_exit_v} В)\n"
                            f"📊 Резерв встановлено на <b>{applied}%</b> (заряд {round(level, 1)}% - 1%)"
                        )
                        return
                    except Exception as e:
                        self._log_error(f"ERROR -> Вихід з Off-Grid: {e}")
                        self.send_telegram(f"⚠️ Помилка виходу з автономного режиму: {e}")
            else:
                self.ticks_offgrid_exit = 0

        if self.forced_offgrid:
            return

        # --- ПРІОРИТЕТ 2: Відключення / включення звичайного заряду (self_consumption) ---
        if not self.charge_paused:
            if 50.0 < v_l1 < charge_stop_v:
                self.ticks_charge_stop += 1
                self.ticks_charge_start = 0
                self.ticks_fast_start = 0
                if self.ticks_charge_stop >= self.confirm_ticks:
                    self.ticks_charge_stop = 0
                    try:
                        self._log(f"ACTION -> Зупинка заряду: self_consumption + резерв {standby_res}% (було {curr_res}%)")
                        if self.fast_charge_active:
                            self._call_set_mode("self_consumption")
                        applied = self._call_set_reserve(standby_res) if curr_res > standby_res else curr_res
                        self.charge_paused = True
                        self.fast_charge_active = False
                        self.last_action_ts = now
                        self.send_telegram(
                            f"⏸ <b>Автоматика: заряд батареї призупинено</b>\n"
                            f"⚡ Напруга L1: <b>{v_l1} В</b> (поріг &lt; {charge_stop_v} В)\n"
                            f"📉 Резерв знижено до <b>{applied}%</b> (заряд {round(level, 1)}% - 1%)"
                        )
                        return
                    except Exception as e:
                        self._log_error(f"ERROR -> Зупинка заряду: {e}")
                        self.send_telegram(f"⚠️ Помилка зниження резерву: {e}")
            elif v_l1 >= charge_start_v and curr_res < max_res:
                self.ticks_charge_start += 1
                self.ticks_charge_stop = 0
                if self.ticks_charge_start >= self.confirm_ticks:
                    self.ticks_charge_start = 0
                    try:
                        self._log(f"ACTION -> Дотягування резерву до максимуму: ставимо {max_res}% (було {curr_res}%)")
                        applied = self._call_set_reserve(max_res)
                        self.charge_paused = False
                        self.last_action_ts = now
                        self.send_telegram(
                            f"▶️ <b>Автоматика: заряд батареї увімкнено</b>\n"
                            f"⚡ Напруга L1: <b>{v_l1} В</b> (поріг ≥ {charge_start_v} В)\n"
                            f"📈 Резерв піднято до максимуму: <b>{applied}%</b>"
                        )
                        return
                    except Exception as e:
                        self._log_error(f"ERROR -> Включення заряду: {e}")
                        self.send_telegram(f"⚠️ Помилка відновлення резерву: {e}")
            else:
                self.ticks_charge_stop = 0
                self.ticks_charge_start = 0
        else:
            if v_l1 >= charge_start_v:
                self.ticks_charge_start += 1
                self.ticks_charge_stop = 0
                if self.ticks_charge_start >= self.confirm_ticks:
                    self.ticks_charge_start = 0
                    try:
                        self._log(f"ACTION -> Включення звичайного заряду (self_consumption): резерв {max_res}% (було {curr_res}%)")
                        self._call_set_mode("self_consumption")
                        applied = self._call_set_reserve(max_res)
                        self.charge_paused = False
                        self.fast_charge_active = False
                        self.last_action_ts = now
                        self.send_telegram(
                            f"▶️ <b>Автоматика: заряд батареї увімкнено (1.85 кВт)</b>\n"
                            f"⚡ Напруга L1: <b>{v_l1} В</b> (поріг ≥ {charge_start_v} В)\n"
                            f"📈 Резерв піднято до максимуму: <b>{applied}%</b>"
                        )
                        return
                    except Exception as e:
                        self._log_error(f"ERROR -> Включення заряду: {e}")
                        self.send_telegram(f"⚠️ Помилка відновлення резерву: {e}")
            else:
                self.ticks_charge_start = 0
            return

        # --- ПРІОРИТЕТ 3: Прискорений заряд (~3.7 кВт у режимі backup) при високій напрузі L1 ---
        if not self.fast_charge_active:
            if v_l1 >= fast_charge_start_v and level < (max_res - 1):
                self.ticks_fast_start += 1
                self.ticks_fast_stop = 0
                if self.ticks_fast_start >= self.confirm_ticks:
                    self.ticks_fast_start = 0
                    try:
                        self._log(f"ACTION -> Увімкнення швидкого заряду (backup): L1={v_l1}V >= {fast_charge_start_v}V")
                        self._call_set_mode("backup")
                        if curr_res < max_res:
                            self._call_set_reserve(max_res)
                        self.fast_charge_active = True
                        self.last_action_ts = now
                        self.send_telegram(
                            f"⚡ <b>Автоматика: увімкнено прискорений заряд (~3.7 кВт)</b>\n"
                            f"🔌 Напруга L1 висока: <b>{v_l1} В</b> (поріг ≥ {fast_charge_start_v} В)\n"
                            f"🔋 Режим перемкнено на <b>backup</b> до досягнення <b>{max_res}%</b>"
                        )
                    except Exception as e:
                        self._log_error(f"ERROR -> Увімкнення швидкого заряду: {e}")
                        self.send_telegram(f"⚠️ Помилка перемикання в режим backup: {e}")
            else:
                self.ticks_fast_start = 0
        else:
            # Вихід зі швидкого заряду назад у self_consumption, якщо L1 просіла нижче fast_charge_stop_v або батарея вже заряджена до max_res
            if (50.0 < v_l1 < fast_charge_stop_v) or (level >= max_res):
                self.ticks_fast_stop += 1
                self.ticks_fast_start = 0
                if self.ticks_fast_stop >= self.confirm_ticks:
                    self.ticks_fast_stop = 0
                    reason = (
                        f"заряд досяг {round(level, 1)}% (ціль {max_res}%)"
                        if level >= max_res
                        else f"напруга L1 знизилась до {v_l1} В (поріг < {fast_charge_stop_v} В)"
                    )
                    try:
                        self._call_set_mode("self_consumption")
                        self.fast_charge_active = False
                        self.last_action_ts = now
                        if level >= max_res:
                            applied = self._call_set_reserve(standby_res)
                            self.charge_paused = True
                            self._log(f"ACTION -> Цільовий заряд досягнуто ({round(level, 1)}% >= {max_res}%): перехід в очікування (Res={applied}%)")
                            self.send_telegram(
                                f"✅ <b>Автоматика: заряд досяг цілі ({round(level, 1)}%) — режим очікування</b>\n"
                                f"📊 Режим <b>self_consumption</b>, резерв <b>{applied}%</b>"
                            )
                        else:
                            applied = self._call_set_reserve(max_res)
                            self.charge_paused = False
                            self._log(f"ACTION -> Повернення в self_consumption (~1.85 кВт): {reason}")
                            self.send_telegram(
                                f"🔄 <b>Автоматика: перехід у штатний заряд (self_consumption)</b>\n"
                                f"ℹ️ Причина: {reason}"
                            )
                    except Exception as e:
                        self._log_error(f"ERROR -> Вихід зі швидкого заряду: {e}")
                        self.send_telegram(f"⚠️ Помилка повернення в self_consumption: {e}")
            else:
                self.ticks_fast_stop = 0
