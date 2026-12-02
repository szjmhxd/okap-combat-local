from src.char.base_char import BaseChar


class Shalle(BaseChar):
    display_name = "夏儿"
    # 星鸣技「旋光」：说明冷却 16s，598% 光伤并把目标拉到近身，切换主控不打断施放。
    SKILL_CD = {"e": 16.0}
    # 星协技「踏步」：入场触发，338% 光伤并可直接接普攻第五段。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "in"
    HEAVY_DOWN_TIME = 3.6
    HEAVY_SETTLE_TIME = 0.35
    # E 的施放确认早于技能演出结束，立刻长按左键会被演出吃掉，等 0.5 秒再重击。
    E_TO_HEAVY_DELAY = 0.7

    def do_perform(self) -> None:
        # 优先级：F 破盾（独占输入）> E 后整套连招 > 站场平 A。
        # 连招期间锁住切人，只有 F 能打断；被打断就结束这套连招。
        # E 必须确认图标熄灭才认为放出来了：切人动画会吃掉按键，误判一次就是
        # 一整套 3.6s 空蓄力（实机出现过好几次）。
        if not self.cast_skill("e", require_confirm=True):
            self.task.log_info(
                f"shalle field: E not cast (cd {self.skill_cd_remaining('e'):.1f}s) -> r/q/8a, "
                f"assist {'ready' if self.assist_ready(self.task.frame) else 'cd'}")
            self.cast_skill("r")
            self.cast_skill("q")
            self.tap_attack(8)
            return
        e_done = self.task.active_time()
        self.task.log_info(f"shalle combo: E confirmed at t={e_done:.2f}, wait {self.E_TO_HEAVY_DELAY:.2f}s")
        with self.combat.combo_lock():
            self.sleep(self.E_TO_HEAVY_DELAY)
            self.task.log_info(
                f"shalle combo: {self.task.active_time() - e_done:.2f}s after E, start heavy "
                f"({self.HEAVY_DOWN_TIME:.2f}s)")
            if not self.hold_attack(self.HEAVY_DOWN_TIME, settle=self.HEAVY_SETTLE_TIME):
                self.task.log_info(
                    f"shalle combo: heavy interrupted {self.task.active_time() - e_done:.2f}s after E, "
                    f"drop r/q/attacks")
                return
            self.task.log_info(
                f"shalle combo: heavy finished {self.task.active_time() - e_done:.2f}s after E -> cast r/q")
            r_ok = self.cast_skill("r")
            q_ok = self.cast_skill("q")
            self.task.log_info(
                f"shalle combo: r={'sent' if r_ok else 'none'} q={'sent' if q_ok else 'none'} "
                f"at {self.task.active_time() - e_done:.2f}s after E")
            self.tap_attack(8)
