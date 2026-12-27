import os
import time
import logging
from typing import Callable, Optional, Dict, Any

DEBUG_LOG = str(os.getenv("AUTO_DEBUG_LOG", "false")).strip().lower() in ("1", "true", "yes", "on")

logger = logging.getLogger("deye_auto")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("[DEYE-AUTO] %(asctime)s | %(message)s", datefmt="%H:%M:%S"))
    logger.addHandler(handler)
logger.setLevel(logging.INFO if DEBUG_LOG else logging.CRITICAL + 10)
logger.propagate = False

CONFIRM_TICKS = max(1, int(os.getenv("AUTO_CONFIRM_TICKS", "2")))
COOLDOWN_SEC = max(5, int(os.getenv("DEYE_AUTO_COOLDOWN_SEC", "20")))


class DeyeAutomation:
    def __init__(
        self,
        set_current_fn: Optional[Callable[[int], bool]] = None,
        set_charge_fn: Optional[Callable[[int], bool]] = None,
        notify_fn: Optional[Callable[[str], None]] = None,
    ):
        self.set_current_fn = set_current_fn or set_charge_fn
        self.notify_fn = notify_fn
        self.reduced_mode: Optional[bool] = None
        self._low_ticks = 0
        self._high_ticks = 0
        self._last_action_ts = 0.0
        self._synced = False

    def step(self, deye_data: Optional[Dict[str, Any]], vs: Dict[str, Any]) -> None:
        if not deye_data or not deye_data.get("online"):
            return

        grid_v = deye_data.get("grid_v")
        if grid_v is None or grid_v < 50.0:
            self._low_ticks = 0
            self._high_ticks = 0
            return

        high_v = float(vs.get("deye_high_v", 210.0))
        low_v = float(vs.get("deye_low_v", 195.0))
        max_a = int(vs.get("deye_max_charge_a", 40))
        min_a = int(vs.get("deye_min_charge_a", 10))
        curr_limit = deye_data.get("grid_charge_limit_a")
        bat_v = deye_data.get("bat_v") or 53.0
        soc = deye_data.get("soc")
        max_soc = int(vs.get("deye_max_charge_soc", 94))

        if soc is not None and max_soc < 100 and float(soc) >= max_soc:
            self._low_ticks = 0
            self._high_ticks = 0
            if DEBUG_LOG:
                logger.info(f"SKIP -> SOC={soc}% >= max_soc={max_soc}%, зміну струму вимкнено")
            return

        if not self._synced and curr_limit is not None:
            self._synced = True
            if curr_limit <= min_a:
                self.reduced_mode = True
            elif curr_limit >= max_a:
                self.reduced_mode = False
            if DEBUG_LOG:
                logger.info(f"SYNC -> limit={curr_limit}A, reduced={self.reduced_mode}")

        now = time.time()
        cd_left = max(0, int(COOLDOWN_SEC - (now - self._last_action_ts)))

        if DEBUG_LOG:
            logger.info(
                f"GridV={grid_v}V | SOC={soc}% | Limit={curr_limit}A | "
                f"State(reduced={self.reduced_mode}, cd={cd_left}s) | "
                f"Ticks(low={self._low_ticks}, high={self._high_ticks}) | "
                f"Cfg: v({low_v}/{high_v}), a({min_a}/{max_a})"
            )

        if cd_left > 0:
            return

        if grid_v < low_v:
            self._low_ticks += 1
            self._high_ticks = 0
            if self._low_ticks >= CONFIRM_TICKS:
                if self.reduced_mode is not True or (curr_limit is not None and curr_limit != min_a):
                    self._apply_limit(min_a, grid_v, bat_v, soc, is_reduced=True)
                self._low_ticks = 0
        elif grid_v >= high_v:
            self._high_ticks += 1
            self._low_ticks = 0
            if self._high_ticks >= CONFIRM_TICKS:
                if self.reduced_mode is not False or (curr_limit is not None and curr_limit != max_a):
                    self._apply_limit(max_a, grid_v, bat_v, soc, is_reduced=False)
                self._high_ticks = 0
        else:
            self._low_ticks = 0
            self._high_ticks = 0

    def _apply_limit(self, target_a: int, grid_v: float, bat_v: float, soc: Any, is_reduced: bool) -> None:
        if not self.set_current_fn:
            return
        if DEBUG_LOG:
            logger.info(f"ACTION -> Встановлюємо ліміт заряду Deye: {target_a}A (GridV={grid_v}V)")
        ok = self.set_current_fn(target_a)
        if ok:
            self.reduced_mode = is_reduced
            self._last_action_ts = time.time()
            est_kw = round((target_a * float(bat_v)) / 1000.0, 2)
            icon = "⚠️" if is_reduced else "✅"
            state_txt = "знижено" if is_reduced else "відновлено"
            if self.notify_fn:
                msg = (
                    f"{icon} <b>Автоматика Deye: струм заряду {state_txt}</b>\n"
                    f"🔌 Вхідна напруга Deye: <b>{round(grid_v, 1)} В</b>\n"
                    f"⚡ Новий ліміт: <b>{target_a} А</b> (~{est_kw} кВт)\n"
                    f"🔋 Заряд АКБ Deye: <b>{soc}%</b>"
                )
                self.notify_fn(msg)
        elif DEBUG_LOG:
            logger.info(f"ERROR -> Не вдалося записати ліміт {target_a}A у регістр Deye")
