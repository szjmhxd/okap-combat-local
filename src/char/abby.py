"""阿比 · 5★ 水/木 · 爆发输出 / 架势破坏 / 重击伤害（分类：破坏）。

连招是「E → 派生重击（第三型）→ R 吃印记 → 12 段平 A → 再一发派生重击」。
E 给 2 枚水印记，R 消耗后挂敌方受伤 +15%（20s）和「趁胜追击」层数，后面的
平 A 和第二次重击全吃这层 debuff。第三型对架势槽伤害最高，所以她是破盾手。
"""

from src.char._roles import BurstChar
from src.char.base_char import SwitchPriority


class Abby(BurstChar):
    display_name = "阿比"

    # 星鸣技「阿比突击」：24s 冷却，180% 水伤、2 枚水印记、命中回 5 点星决蓄能。
    SKILL_CD = {"e": 24.0}
    # 星协技「阿比咆哮」：入场触发，125% 水伤，此时长按攻击可派生特殊重击第三型。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "in"
    # E 24s 一转，连招约 8s，留 10s 给中间的空档。
    RETURN_INTERVAL = 20.0

    # 第三型蓄力：由普攻第三/四段派生，蓄力越久段数越多（120/180/320%）。
    HEAVY_DOWN_TIME = 2.5
    # 连续平 A 之后再蓄力，间隔被拉长，需要按得更久。
    HEAVY_AFTER_TAP = 3.5
    HEAVY_SETTLE = 0.35
    # E 的施放确认早于演出结束，立刻长按会被吃掉。
    E_TO_HEAVY_DELAY = 0.7
    # 实测连打 12 次（周期 0.165s），复刻手感而不是按游戏内命中数推算。
    TAP_COUNT = 12
    NO_ENEMY_ABORT = 1.0

    def get_switch_priority(self, current_char=None) -> int:
        """E 或入场协技转好才上场：伤害和派生窗口都挂在这两个技能上。

        首领破盾失衡（BREAK）时不上场——她那套「E → 长重击 → R → 12 段平 A」
        占场八秒多，正好把 ×150% 的增伤窗口吃在低效段上，这段时间该留给站场输出。

        狂暴（FURY）是反过来的一面：她是唯一的破盾手，第三型对架势槽伤害最高，
        只有她在场才能打掉护盾，而打破第一节护盾可以打断狂暴。fury 无法预判，
        所以不提前蹲场，只在「已经在狂暴 + 手上确实有技能」时用 MUST 插进去，
        压过站场位的请求；没技能就照常轮换，不在狂暴里空挥。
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

    def _heavy(self, duration: float) -> bool:
        return self.hold_attack(duration, settle=self.HEAVY_SETTLE,
                                stop_without_enemy=self.NO_ENEMY_ABORT)

    def _has_mark(self) -> bool:
        marks = self.state.element_marks
        return marks.get("water", 0) + marks.get("wood", 0) > 0

    def do_perform(self) -> None:
        if self.combat.in_break_window():
            # 失衡期：整套 8 秒连招吃不满 4 秒窗口，只补一个 E（快、带印记），
            # 然后交回站场输出。
            e_ok = self.cast_skill("e")
            self.task.log_info(
                f"abby: boss broken -> skip heavy/r, e={'sent' if e_ok else 'cd'}, yield field")
            self.tap_attack(4)
            return
        if not self.cast_skill("e", require_confirm=True):
            self.task.log_info(
                f"abby combo: E not cast (cd {self.skill_cd_remaining('e'):.1f}s) -> r/q/a/heavy")
            if self._has_mark():
                self.cast_skill("r")
            self.cast_skill("q")
            self.tap_attack()
            self._heavy(self.HEAVY_AFTER_TAP)
            return
        e_done = self.task.active_time()
        self.task.log_info(
            f"abby combo: E confirmed, assist="
            f"{'ready' if self.assist_ready(self.task.frame) else 'cd'}, "
            f"wait {self.E_TO_HEAVY_DELAY:.2f}s -> heavy {self.HEAVY_DOWN_TIME:.2f}s")
        with self.combat.combo_lock():
            self.sleep(self.E_TO_HEAVY_DELAY)
            if not self._heavy(self.HEAVY_DOWN_TIME):
                self.task.log_info(
                    f"abby combo: heavy interrupted {self.task.active_time() - e_done:.2f}s after E, "
                    f"drop r/q/attacks")
                return
            # R 消耗 E 给的 2 枚水印记：敌方受伤 +15%（20s）+ 2 层「趁胜追击」。
            # 后面的 12 次平 A 和第二次重击都吃这层 debuff。
            r_ok = self.cast_skill("r")
            q_ok = self.cast_skill("q")
            self.task.log_info(
                f"abby combo: heavy done {self.task.active_time() - e_done:.2f}s after E -> "
                f"r={'sent' if r_ok else 'none'} q={'sent' if q_ok else 'none'}")
            self.tap_attack()
            self._heavy(self.HEAVY_AFTER_TAP)
            self.task.log_info(
                f"abby combo: total={self.task.active_time() - e_done:.2f}s "
                f"next_e_in={self.skill_cd_remaining('e'):.1f}s")
