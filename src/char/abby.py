"""阿比 · 5★ 水/木 · 爆发输出 / 架势破坏 / 重击伤害（分类：破坏）。

核心是「重击第三型」，不是随便一发蓄力：

- **第二型**：普攻第二段后长按，160% + 聚拢 + 回 3 点星决蓄能。
  另外「施放星鸣技后一定时间内长按」也会给这一型。
- **第三型**：普攻第三/四段后长按，三段 120/180/320%（合计 620%），
  末段可消耗 2 枚水/木印记造成超限伤害，**对架势槽造成大量伤害**。
  每消耗 1 枚印记给敌方 1 层「趁胜追击」（架势破坏期间非超限伤害 +10%，至多 6 层）。
- 星赐「灵龙之息」：重击命中后敌方架势破坏效率 +30%（24s）。
- 星携技「阿比咆哮」：**入场**触发，之后长按可直接派生特殊第三型。

以前 E 之后是 `sleep(0.7) → 长按 2.5s`，正好落在「E 后一定时间内」的窗口里，
打出来的是 **160% 的第二型**，而不是 620% 的第三型——这是这份文件最大的问题。
要出第三型必须先打 3~4 段普攻，所以现在统一走 ``_third_form``。

轴：
    常规    E（2 水印记）→ 普攻 8 段 → 第三型（吃 2 枚印记）
            → R（1170% + 敌方受伤 +15% 20s）→ Q
            → 普攻 8 段 → 第三型
    狂暴    同上但普攻只打 4 段，把时间全给蓄力（架势伤害才是破盾关键）
    破盾    只打 E + R + Q：2.5 秒蓄力会把出手点推出 4 秒增伤窗口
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
    # 第三型前面的普攻段数：8 次点击约 1.3s，够打到第三/四段，
    # 同时把「E 后派生第二型」的窗口耗掉，长按才是第三型。
    PRE_HEAVY_ATTACKS = 8
    # 狂暴期压缩到 4 段：0.66s 就够到第三段，把时间留给蓄力。
    FURY_TAPS = 4
    NO_ENEMY_ABORT = 1.0

    def get_switch_priority(self, current_char=None) -> int:
        """E 或入场协技转好才上场：伤害和派生窗口都挂在这两个技能上。

        首领破盾失衡（BREAK）时不上场——她那套「E → 普攻 → 长蓄力 → R」
        占场七八秒，正好把 ×150% 的增伤窗口吃在低效段上，这段时间该留给站场输出。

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

    def _third_form(self, taps: int, duration: float) -> bool:
        """普攻到三/四段后长按，派生重击第三型（620% + 超限 + 架势伤害）。

        不能省掉前面的普攻：E 后直接长按只会出第二型（160%），
        少掉 460% 和整套超限/架势收益。
        """
        self.tap_attack(taps)
        return self._heavy(duration)

    def _has_mark(self) -> bool:
        marks = self.state.element_marks
        return marks.get("water", 0) + marks.get("wood", 0) > 0

    def do_perform(self) -> None:
        if self.combat.in_break_window():
            # 失衡期只有 4 秒增伤：只打出手最快的两下（E 180% + R 1170%），
            # 不蓄力，也不补普攻，然后把场子交回站场输出。
            e_ok = self.cast_skill("e", require_confirm=True)
            r_ok = self.cast_skill("r")
            q_ok = self.cast_skill("q")
            self.task.log_info(
                f"abby: boss broken -> e/r/q only, "
                f"e={'sent' if e_ok else 'cd'} r={'sent' if r_ok else 'none'} "
                f"q={'sent' if q_ok else 'none'}, yield field")
            return

        if self.combat.in_fury():
            # 狂暴期目标是尽快打空架势槽：第三型 > 其他一切，普攻只打够派生段数。
            with self.combat.combo_lock():
                e_ok = self.cast_skill("e", require_confirm=True)
                if e_ok:
                    self.sleep(self.E_TO_HEAVY_DELAY)
                self._third_form(self.FURY_TAPS, self.HEAVY_DOWN_TIME)
                r_ok = self.cast_skill("r")
                q_ok = self.cast_skill("q")
                self.task.log_info(
                    f"abby fury: e={'sent' if e_ok else 'cd'} "
                    f"r={'sent' if r_ok else 'none'} q={'sent' if q_ok else 'none'} "
                    f"next_e_in={self.skill_cd_remaining('e'):.1f}s")
            return

        if not self.cast_skill("e", require_confirm=True):
            # E 没放出来（通常是被切人动画吃掉）：协技如果刚触发，长按仍可派生
            # 特殊第三型；否则至少打一发第三型，再放 R/Q 收场。
            self.task.log_info(
                f"abby combo: E not cast (cd {self.skill_cd_remaining('e'):.1f}s) -> "
                f"heavy/r/q")
            with self.combat.combo_lock():
                assist = self.assist_ready(self.task.frame)
                self._third_form(self.FURY_TAPS if assist else self.PRE_HEAVY_ATTACKS,
                                 self.HEAVY_DOWN_TIME)
                r_ok = self.cast_skill("r")
                q_ok = self.cast_skill("q")
                self.task.log_info(
                    f"abby combo: no-E route assist={'yes' if assist else 'no'} "
                    f"r={'sent' if r_ok else 'none'} q={'sent' if q_ok else 'none'} "
                    f"marks={'yes' if self._has_mark() else 'no'}")
            return

        e_done = self.task.active_time()
        self.task.log_info(
            f"abby combo: E confirmed, assist="
            f"{'ready' if self.assist_ready(self.task.frame) else 'cd'}, "
            f"wait {self.E_TO_HEAVY_DELAY:.2f}s -> {self.PRE_HEAVY_ATTACKS} taps "
            f"-> heavy {self.HEAVY_DOWN_TIME:.2f}s (third form)")
        with self.combat.combo_lock():
            self.sleep(self.E_TO_HEAVY_DELAY)
            # 印记先给第三型：末段超限 + 大量架势伤害，还能拿 2 层「趁胜追击」。
            if not self._third_form(self.PRE_HEAVY_ATTACKS, self.HEAVY_DOWN_TIME):
                # 被打断也要把 Q 放掉：Q 有独立充能，压着不用就是浪费。
                q_ok = self.cast_skill("q")
                self.task.log_info(
                    f"abby combo: heavy interrupted {self.task.active_time() - e_done:.2f}s "
                    f"after E, drop r/attacks, q={'sent' if q_ok else 'none'}")
                return
            # R 1170% + 敌方受伤 +15%（20s）；印记多半已被第三型吃完，
            # 少了超限那一段，但增伤和倍率本身照样拿。
            r_ok = self.cast_skill("r")
            if r_ok:
                # 等 R 的演出走完再按普攻，否则起手会被吃掉。
                self.wait_action(0.3)
            self.task.log_info(
                f"abby combo: heavy done {self.task.active_time() - e_done:.2f}s after E -> "
                f"r={'sent' if r_ok else 'none'} "
                f"marks_left={'yes' if self._has_mark() else 'no'}")
            # 第二发第三型吃完 R 的 20s 增伤，最后才按 Q 收场：
            # Q 只要就绪就一定放出去，不再夹在两发第三型中间。
            self._third_form(self.PRE_HEAVY_ATTACKS, self.HEAVY_AFTER_TAP)
            q_ok = self.cast_skill("q")
            self.task.log_info(
                f"abby combo: total={self.task.active_time() - e_done:.2f}s "
                f"q={'sent' if q_ok else 'none'} "
                f"next_e_in={self.skill_cd_remaining('e'):.1f}s")
