"""夏儿 · 5★ 水/光 · 爆发输出 / 重击伤害（分类：爆发）。

伤害几乎全压在「投枪」上，而投枪倍率取决于两件事：

1. 有「勇毅」→ 满蓄重击变成投枪（350% 光伤）；没有勇毅只是普通突刺（50%）。
2. 施放星鸣技/星决技后 8 秒内，身上有 **2 枚**水印记或 **2 枚**光印记
   → 投枪伤害再 +300%。

第 2 条以前是漏的：E「旋光」只给 1 枚光印记，1 枚不满足条件。必须靠
「技能结束后普攻直接第五段」补两段普攻——第六段命中给 1 枚水印记（凑满 2 水），
同时把「勇毅」刷新回 8 秒。所以轴是：

    E（勇毅 + 1 光印记）
      → 普攻 2 段（2 水印记 + 勇毅刷新）
      → 投枪（350% × 4）
      → R（1540% + 勇毅 + 1 光印记）
      → 普攻 2 段（水印记还在，没被消耗）
      → 投枪（350% × 4）
      → Q（星结合击）

时间预算：0.7s 等待 + 0.33s 普攻 + 3.6s 蓄力 = 4.6s < 勇毅 8s，安全余量 3.4s。

**普攻六段后能不能再投一枪**：能。第六段命中会给「勇毅」8s + 1 枚水印记，
满蓄重击照样是投枪。但 +300% 还额外要求「E/R 之后 8 秒内」，普攻给不了这个窗口，
所以窗口外的投枪只有 350%——比普攻六段本身的 441% 还低，不值得为它蓄 3.6s。
窗口内则相反：技能结束后普攻直接从第五段起手，2 段（0.33s）就到第六段，
比从第一段打满六段（约 1.7s）省 5 倍时间，8 秒窗口才够用。

**没 R 怎么办**：第二发投枪必须靠 R 自己的 8s「勇毅」，此时 E 的窗口早已结束。
不追第二枪，改为把普攻打满六段拿「勇毅 + 1 水印记」——这是下一轮 E 一好
就能直接投枪的起手条件。Q 放在普攻之后，避免它带离场时把这段吃掉。
"""

from src.char._roles import BurstChar


class Shalle(BurstChar):
    display_name = "夏儿"

    # 星鸣技「旋光」：16s 冷却，460% 光伤并把目标拉到近身，「勇毅」8s。
    SKILL_CD = {"e": 16.0}
    # 星协技「踏波」：入场触发，260% 光伤，可直接接普攻第五段。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "in"
    # E 16s 一转，留 4s 给这套约 10s 的连招。
    RETURN_INTERVAL = 14.0

    # 满蓄力投枪：按太短会变成普通突刺（50%），3.6s 是本地实测值。
    HEAVY_DOWN_TIME = 3.6
    HEAVY_SETTLE = 0.35
    # E 的施放确认早于演出结束，立刻长按会被演出吃掉。注释写 0.5s、
    # 实机反复调到 0.7s 才稳定出投枪，别再往下压。
    E_TO_HEAVY_DELAY = 0.7
    # 投枪前补的普攻段数：技能后直接第五段，2 段到第六段。
    # 第六段命中给 1 枚水印记，是凑满「2 枚」的唯一来源。
    MARK_ATTACKS = 2
    # 收尾普攻：打到第六段再领一次「勇毅」，留给下一轮进场。
    CLOSING_TAPS = 8
    NO_ENEMY_ABORT = 1.0

    def _throw(self) -> bool:
        return self.hold_attack(self.HEAVY_DOWN_TIME, settle=self.HEAVY_SETTLE,
                                stop_without_enemy=self.NO_ENEMY_ABORT)

    def _marks_ready(self) -> bool:
        """2 枚水 或 2 枚光：+300% 的硬性条件。

        印记读数在切人后会滞后一帧（CombatState 逐元素确认），所以这里只当
        参考用于日志，不拿它决定打不打——真正保证条件的是「技能后补 2 段普攻」。
        """
        marks = self.state.element_marks
        return marks.get("water", 0) >= 2 or marks.get("light", 0) >= 2

    def do_perform(self) -> None:
        # E 必须确认图标熄灭才认为放出来：切人动画会吃掉按键，
        # 误判一次就是一整套 3.6s 的空蓄力（实机出现过好几次）。
        if not self.cast_skill("e", require_confirm=True):
            self.task.log_info(
                f"shalle field: E not cast (cd {self.skill_cd_remaining('e'):.1f}s) -> r/throw/q")
            # R 自己也给 8s「勇毅」，所以即使没有 E 也应该投一枪；
            # 只是印记通常不够 2 枚，这一发大概率吃不到 +300%。
            with self.combat.combo_lock():
                r_ok = self.cast_skill("r")
                if r_ok:
                    self.wait_action(0.2)
                    self.tap_attack(self.MARK_ATTACKS)
                    self._throw()
                # 普攻先打满（第六段给「勇毅」+ 1 枚水印记），Q 留到最后走。
                # 没 R 时这一段就是下一轮投枪唯一的起手条件，不能被 Q 吃掉。
                self.tap_attack(self.CLOSING_TAPS)
                q_ok = self.cast_skill("q")
            self.task.log_info(
                f"shalle field: r={'sent' if r_ok else 'none'} q={'sent' if q_ok else 'none'} "
                f"marks={'yes' if self._marks_ready() else 'no'}")
            return
        with self.combat.combo_lock():
            self.sleep(self.E_TO_HEAVY_DELAY)
            e_done = self.task.active_time()
            # 先补两段普攻：第 2 枚水印记 + 勇毅刷新，投枪才能吃到 +300%。
            self.tap_attack(self.MARK_ATTACKS)
            self.task.log_info(
                f"shalle combo: {self.task.active_time() - e_done:.2f}s after E, "
                f"marks={'ready' if self._marks_ready() else 'unknown'} "
                f"-> throw {self.HEAVY_DOWN_TIME:.2f}s")
            if not self._throw():
                # 被打断也要把 Q 放掉：Q 只受 24s 充能限制，压着不用就是纯浪费。
                q_ok = self.cast_skill("q")
                self.task.log_info(
                    f"shalle combo: throw interrupted after E, drop r, "
                    f"q={'sent' if q_ok else 'none'}")
                return
            self.task.log_info("shalle combo: throw done -> cast r/q")
            r_ok = self.cast_skill("r")
            if r_ok:
                # R 刷新勇毅 8s；水印记没有被投枪消耗，第二枪照样吃 +300%。
                self.wait_action(0.4)
                self.tap_attack(self.MARK_ATTACKS)
                self._throw()
            # R 没能量（最常见）：不追第二枪——没有 E/R 的 8s 窗口，投枪只有 350%，
            # 比普攻六段的 441% 还低，硬蓄 3.6s 纯亏。改为把普攻打满：
            # 第六段给「勇毅」+ 1 枚水印记，正好是下一轮 E 一好就能直接投枪的条件。
            self.tap_attack(self.CLOSING_TAPS)
            q_ok = self.cast_skill("q")
            self.task.log_info(
                f"shalle combo: r={'sent' if r_ok else 'none'} q={'sent' if q_ok else 'none'} "
                f"marks={'ready' if self._marks_ready() else 'unknown'} "
                f"next_e_in={self.skill_cd_remaining('e'):.1f}s")
