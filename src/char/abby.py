from src.char.base_char import BaseChar, SwitchPriority


class Abby(BaseChar):
    display_name = "阿比"
    # 星鸣技「阿比突击」：说明冷却 24s，234% 水伤、给 2 枚水印记、命中回 5 点星决蓄能，
    # 施放后一定时间内重击可派生第二型。
    SKILL_CD = {"e": 24.0}
    # 星协技「阿比咆哮」：入场触发，163% 水伤，此时长按攻击可派生特殊重击第三型。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "in"
    # E 后那一下蓄力
    HEAVY_DOWN_TIME = 2.5
    # 连续平 A 之后再蓄力，比开场那一下更长
    HEAVY_AFTER_TAP = 3.5
    HEAVY_SETTLE_TIME = 0.35
    # E 的施放确认早于技能演出结束，立刻长按左键会被演出吃掉，等 0.7 秒再重击。
    E_TO_HEAVY_DELAY = 0.7
    # 实测连打是 12 次点击（周期 0.165s），按原样复刻，不按游戏内实际命中次数推算。
    TAP_COUNT = 12
    # 蓄力中连续这么久看不到敌方血条，说明目标已被清完，直接松手。
    NO_ENEMY_ABORT = 1.0
    # 最短出场间隔：E 和入场协技都是 24s，冷却没好的时候上场只能空 A，把时间让给夏儿。
    RETURN_INTERVAL = 20.0

    def get_switch_priority(self, current_char: BaseChar | None = None) -> int:
        """E 或入场协技转好才上场：这套连招的伤害和派生窗口都挂在这两个技能上。

        首领处于破盾失衡（BREAK）时不上场——盾已经破了，她那套「E → 长重击 → R」
        占场四秒多，正好把 ×150% 的增伤窗口吃在低效段上，这段时间该留给夏儿站场。

        狂暴（FURY）是反过来的一面：她是唯一的破盾手，只有她在场才能打掉护盾、
        而打破第一节护盾可以打断狂暴。fury 没法预判（不知道什么时候触发），所以
        不提前蹲场，只在「已经在狂暴 + 手上确实有技能」时用 MUST 插进去，压过夏儿
        的站场请求；没技能就照常轮换，不在狂暴里空挥。
        """
        if self.combat.in_break_window():
            return SwitchPriority.NO
        last = self.last_switch_in_time
        if last >= 0 and self.task.active_time() - last < self.RETURN_INTERVAL:
            return SwitchPriority.NO
        has_skill = self.skill_off_cooldown("e") or self.assist_ready(self.task.frame)
        if not has_skill:
            return SwitchPriority.NO
        if self.combat.in_fury():
            return SwitchPriority.MUST
        return SwitchPriority.HIGH

    def _has_mark(self) -> bool:
        """E 会给 2 枚水印记。R 消耗印记才挂 18% 易伤和「趁胜追击」层数。"""
        marks = self.state.element_marks
        return marks.get("water", 0) + marks.get("wood", 0) > 0

    def do_perform(self) -> None:
        # 优先级：F 破盾（独占输入）> 入场协技 + E 后整套连招 > 普通轮换。
        # 连招期间锁住切人，只有 F 能打断；被打断就结束这套连招。
        if self.combat.in_break_window():
            # 失衡期：只补一个 E（快、有伤害、留水印记），重击和 R 直接跳过，
            # 点几下平 A 就交回调度器切夏儿站场。她如果本来就在场上，也不会赖着。
            e_ok = self.cast_skill("e")
            self.task.log_info(
                f"abby: boss broken -> skip heavy/r, e={'sent' if e_ok else 'cd'}, yield field")
            self.tap_attack(4)
            return
        if not self.cast_skill("e", require_confirm=True):
            self.task.log_info(
                f"abby combo: E not cast (cd {self.skill_cd_remaining('e'):.1f}s) -> r/q/12a/heavy")
            if self._has_mark():
                self.cast_skill("r")
            self.cast_skill("q")
            self.tap_attack()
            self.hold_attack(self.HEAVY_AFTER_TAP, settle=self.HEAVY_SETTLE_TIME,
                             stop_without_enemy=self.NO_ENEMY_ABORT)
            return
        e_done = self.task.active_time()
        self.task.log_info(
            f"abby combo: E confirmed, assist={'triggered' if self.assist_ready(self.task.frame) else 'cd'}, "
            f"wait {self.E_TO_HEAVY_DELAY:.2f}s -> heavy {self.HEAVY_DOWN_TIME:.2f}s")
        with self.combat.combo_lock():
            self.sleep(self.E_TO_HEAVY_DELAY)
            if not self.hold_attack(self.HEAVY_DOWN_TIME, settle=self.HEAVY_SETTLE_TIME,
                                    stop_without_enemy=self.NO_ENEMY_ABORT):
                self.task.log_info(
                    f"abby combo: heavy interrupted {self.task.active_time() - e_done:.2f}s after E, "
                    f"drop r/q/attacks")
                return
            # R 消耗 E 给的 2 枚水印记：敌方受伤 +18% 持续 20s，并叠 2 层「趁胜追击」。
            # 后面的 12 次平 A 和第二次重击都吃这层 debuff。
            r_ok = self.cast_skill("r")
            q_ok = self.cast_skill("q")
            self.task.log_info(
                f"abby combo: heavy done {self.task.active_time() - e_done:.2f}s after E -> "
                f"r={'sent' if r_ok else 'none'} q={'sent' if q_ok else 'none'}")
            self.tap_attack()
            self.hold_attack(self.HEAVY_AFTER_TAP, settle=self.HEAVY_SETTLE_TIME,
                             stop_without_enemy=self.NO_ENEMY_ABORT)
