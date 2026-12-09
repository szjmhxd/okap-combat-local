"""阿比 / 艾妮丝 / 夏儿：角色机制驱动的三段轮换。

和官方默认方案的区别在于「谁因为什么上场」：

    阿比（破盾手）   E 或入场协技转好才上场；一套打满
                    E → 普攻 8 段 → 重击第三型（620%）→ R → Q。
                    狂暴期把普攻压到 4 段、时间全给蓄力；失衡期只打 E/R/Q
                    就把场子交回站场输出。
    艾妮丝（辅助） 只认 E 冷却。E 必须确认放出（图标熄灭）才算数，
                    确认后才让 R 吃掉刚拿到的光印记，换全队重击 +15%。
                    离场协技不构成上场理由。
    夏儿（站场）   E/R 之后满蓄 3.6s 投枪（350% × 4），其余时间普攻填充；
                    技能全在冷却时留在场上，不空转切人。

闪避与格挡交给官方 auto_dodge / auto_parry，本方案不接管帧动作，
也不做反击连点——那是另一套自研模块，不属于这份方案。

模块内所有类都以 `_PlanChar` 混入在前的顺序继承内置角色，这样既能覆盖
`cast_skill` / `hold_attack`，又能让 `CharFactory.name_for_behavior()`
顺着 MRO 找到内置角色名（Abby / Anais / Shalle），头像绑定照旧生效。
"""

from __future__ import annotations

import time
from math import isfinite

from src.char.abby import Abby
from src.char.anais import Anais
from src.char.base_char import BaseChar, SkillCastResult, SwitchPriority
from src.char.shalle import Shalle
from src.combat import DefaultScheduler
from src.combat.combat_events import InterruptKind
from src.combat.combat_policy import CombatPolicy
from src.image.combat_hud import battle_visible

TAG = "[okap]"


class _PlanChar:
    """三个角色共用的扩展：技能内部冷却、协技计时、施放确认、连点节奏。"""

    # 技能说明冷却（秒），键为 r/e/q。R 是能量技，只受充能限制，不填。
    SKILL_CD: dict[str, float] = {}
    # 施放本身占用的时间（演出 + 输入），和说明冷却一起算成内部冷却。
    CD_MARGIN = 0.5
    # 星协技：切换角色时自动触发，有独立冷却。"in" 切入触发 / "out" 切出触发。
    ASSIST_CD = 0.0
    ASSIST_TRIGGER = ""
    # require_confirm 模式：隔多久重按一次，最多等多久确认。
    SKILL_RETRY_INTERVAL = 0.25
    SKILL_CONFIRM_WINDOW = 1.2
    # 人手平 A 的实测节奏：每次按下 0.082s，相邻两次按下间隔 0.165s。
    TAP_DOWN_TIME = 0.082
    TAP_INTERVAL = 0.083
    TAP_COUNT = 8
    # 长按期间检查「敌方血条是否还在」的最小间隔，避免每帧跑形态学。
    ENEMY_CHECK_INTERVAL = 0.4

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        # 内部冷却按槽位实例各自记，不写进官方 SlotState（那是官方 dataclass）。
        self._skill_cd_until: dict[str, float] = {}

    # ---------- 技能冷却 ----------

    def skill_cd_remaining(self, key: str) -> float:
        """内部冷却还剩多少秒。没填冷却的技能（R/Q）恒为 0。"""
        until = self._skill_cd_until.get(key)
        if until is None:
            return 0.0
        return max(0.0, until - self.task.active_time())

    def skill_off_cooldown(self, key: str) -> bool:
        """只按内部时钟判断冷却，不读画面，供调度器挑上场时机。"""
        return self.skill_cd_remaining(key) <= 0.0

    def mark_skill_used(self, key: str) -> None:
        """记录施放时刻：说明冷却 + 施放占用，作为下一次可用时间。"""
        cooldown = self.SKILL_CD.get(key, 0.0)
        if cooldown <= 0:
            return
        self._skill_cd_until[key] = self.task.active_time() + cooldown + self.CD_MARGIN

    def assist_cd_remaining(self) -> float:
        """星协技剩余冷却。切入型从最后一次切入算，切出型从最后一次切出算。"""
        if self.ASSIST_CD <= 0:
            return 0.0
        base = self.last_switch_time if self.ASSIST_TRIGGER == "out" else self.last_switch_in_time
        if base < 0:
            return 0.0
        return max(0.0, base + self.ASSIST_CD + self.CD_MARGIN - self.task.active_time())

    def assist_ready(self, frame=None) -> bool:
        """这次上场/下场时星协技会不会触发。

        官方 v0.9.4 的画面侧只暴露 R/E/Q 就绪（`skill_ready`），没有协技徽标
        读数，所以这里只用内部计时兜底。跨战斗后第一次判定可能偏松，属可接受
        误差——协技只影响"值不值得上来一趟"，不影响主循环。
        """
        if self.ASSIST_CD <= 0:
            return False
        return self.assist_cd_remaining() <= 0.0

    # ---------- 施放 ----------

    def cast_skill_once(self, key: str, *, settle: float = 0.35) -> SkillCastResult:
        """最多发一次键。剩余充能使图标持续就绪时，只报告已发键。"""
        if key not in ("r", "e", "q") or not isfinite(settle) or settle < 0:
            raise ValueError("Expected r/e/q and a finite nonnegative settle time")
        if not self.skill_off_cooldown(key):
            return SkillCastResult.NOT_SENT
        for frame in self.action_frames(1.0):
            if not self.skill_ready(key, frame=frame) or self.task.send_key(key) is False:
                return SkillCastResult.NOT_SENT
            self.mark_skill_used(key)
            break
        else:
            return SkillCastResult.NOT_SENT
        result = SkillCastResult.SENT
        until = self.task.active_time() + settle
        for frame in self.action_frames(settle + 1.0):
            if not self.skill_ready(key, frame=frame):
                result = SkillCastResult.CONFIRMED
            if self.task.active_time() >= until:
                break
        return result

    def cast_skill(self, key: str, *, require_confirm: bool = False, settle: float = 0.0) -> bool:
        """在前一段演出结束后施放，返回是否真的放出去了。

        默认模式发出一次键就返回 True：R/Q 这类充能技在剩余能量下图标可能一直亮，
        等确认会连发。``require_confirm=True`` 改成「看到图标熄灭才算成功」，
        按键被切人/演出动画吃掉时按 ``SKILL_RETRY_INTERVAL`` 重按。

        ``settle`` 是「确认放出后再等多久」：图标熄灭只代表进冷却，演出还没走完，
        这段时间里发下一个键会被吃掉（艾妮丝的 E→R 就是这个问题）。
        """
        if not self.skill_off_cooldown(key):
            return False
        if not require_confirm:
            for frame in self.action_frames(5.0):
                if not self.skill_ready(key, frame=frame):
                    return False
                if self.task.send_key(key) is False:
                    return False
                self.mark_skill_used(key)
                if settle:
                    self.wait_action(settle)
                return True
            return False
        pressed = False
        last_press = 0.0
        for frame in self.action_frames(self.SKILL_CONFIRM_WINDOW):
            if not self.skill_ready(key, frame=frame):
                if pressed and settle:
                    self.wait_action(settle)
                return pressed
            now = self.task.active_time()
            if not pressed or now - last_press >= self.SKILL_RETRY_INTERVAL:
                if self.task.send_key(key) is False:
                    return False
                self.mark_skill_used(key)
                pressed = True
                last_press = now
        return False

    # ---------- 动作 ----------

    def tap_attack(self, count: int | None = None) -> bool:
        """按实测的人手节奏连点，复刻玩家的平 A 输入密度。"""
        count = self.TAP_COUNT if count is None else count
        start = self.task.active_time()
        done = self.normal_attack(count, interval=self.TAP_INTERVAL, down_time=self.TAP_DOWN_TIME)
        elapsed = self.task.active_time() - start
        self.task.log_info(
            f"tap_attack: char={self.name} count={count} interval={self.TAP_INTERVAL:.3f}s "
            f"down={self.TAP_DOWN_TIME:.3f}s -> {'done' if done else 'interrupted'} {elapsed:.2f}s")
        return done

    def hold_attack(self, duration: float, *, settle: float = 0.0,
                    stop_without_enemy: float = 0.0) -> bool:
        """保持左键；失焦、换人、帧抢占或目标清空时在原来的输入设备上松开。

        ``stop_without_enemy`` 大于 0 时，长按期间连续这么多秒看不到敌方血条就提前
        松手（目标已被清掉，蓄力没有意义）。
        """
        if any(t < 0 or not isfinite(t) for t in (duration, settle, stop_without_enemy)):
            raise ValueError("Hold and settle times must be finite and nonnegative")
        if not self.wait_action():
            self.task.log_info(f"hold_attack skip: char={self.name} not actionable before mouse_down")
            return False
        interaction = self.task.executor.interaction
        start = self.task.active_time()
        started = time.monotonic()
        reason = "duration elapsed"
        interrupted = False
        no_enemy_since: float | None = None
        next_enemy_check = start
        try:
            interaction.mouse_down(key="left")
            self.task.log_info(
                f"hold_attack down: char={self.name} duration={duration:.2f}s settle={settle:.2f}s"
                + (f" stop_without_enemy={stop_without_enemy:.2f}s" if stop_without_enemy else ""))
            for frame in self.task.loop(time_out=duration, raise_if_time_out=False):
                self.check_combat()
                observed = self.combat.update_state(frame)
                if self.task.executor.interaction is not interaction:
                    reason = "interaction replaced"
                elif not self.state.active:
                    reason = "combat inactive"
                elif observed is not None and observed is not self:
                    reason = f"switched to {observed.name}"
                elif self.combat.handle_frame_action():
                    reason = "frame action (break/parry)"
                elif stop_without_enemy > 0:
                    now = self.task.active_time()
                    if now >= next_enemy_check:
                        next_enemy_check = now + self.ENEMY_CHECK_INTERVAL
                        if enemy_present(frame):
                            no_enemy_since = None
                        elif no_enemy_since is None:
                            no_enemy_since = now
                        elif now - no_enemy_since >= stop_without_enemy:
                            reason = f"no enemy for {now - no_enemy_since:.1f}s"
                            interrupted = True
                            break
                    continue
                else:
                    continue
                interrupted = True
                break
        finally:
            try:
                interaction.mouse_up(key="left")
            finally:
                held = self.task.active_time() - start
                self.task.log_info(
                    f"hold_attack up: char={self.name} reason={reason} "
                    f"held={held:.2f}s real={time.monotonic() - started:.2f}s target={duration:.2f}s")
        if interrupted:
            return False
        if not settle:
            return True
        return self.wait_action(settle)

    # ---------- 战斗状态 ----------

    def in_break_window(self) -> bool:
        """首领刚被破盾、正处在失衡增伤期。"""
        return self.state.active and self.state.boss.broken

    def in_fury(self) -> bool:
        """首领处于狂暴：攻击更密，破盾收益最高。"""
        return self.state.active and self.state.boss.fury


def enemy_present(frame) -> bool:
    """画面里是否还有敌方血条（`battle_visible` 同时看血条与挑战计时）。"""
    return bool(battle_visible(frame))


class AbbyPlan(_PlanChar, Abby):
    """1 号位是破盾手：E → 普攻 8 段 → 重击第三型 → R → Q。"""

    # 星鸣技 24s 冷却，180% 水伤、2 枚水印记、命中回 5 点星决蓄能。
    SKILL_CD = {"e": 24.0}
    # 星协技入场触发，此时长按可派生特殊重击第三型。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "in"
    # E 24s 一转，连招约 8s，留 10s 给中间的空档。
    RETURN_INTERVAL = 20.0

    # 第三型蓄力：由普攻第三/四段派生，蓄得越久段数越多（120/180/320%）。
    HEAVY_DOWN_TIME = 2.5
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

    def get_switch_priority(self, current_char: BaseChar | None = None) -> int:
        """E 或入场协技转好才上场，狂暴期用 MUST 抢场。失衡期不上场。"""
        if self.in_break_window():
            return SwitchPriority.NO
        last = self.last_switch_in_time
        if last >= 0 and self.task.active_time() - last < self.RETURN_INTERVAL:
            return SwitchPriority.NO
        if not (self.skill_off_cooldown("e") or self.assist_ready(self.task.frame)):
            return SwitchPriority.NO
        if self.in_fury():
            return SwitchPriority.MUST
        return SwitchPriority.HIGH

    def _heavy(self, duration: float) -> bool:
        return self.hold_attack(duration, settle=self.HEAVY_SETTLE,
                                stop_without_enemy=self.NO_ENEMY_ABORT)

    def _third_form(self, taps: int, duration: float) -> bool:
        """普攻到三/四段后长按，派生重击第三型（620% + 超限 + 架势伤害）。

        不能省掉前面的普攻：E 后直接长按只出第二型（160%），
        少掉 460% 和整套超限/架势收益。
        """
        self.tap_attack(taps)
        return self._heavy(duration)

    def _has_mark(self) -> bool:
        marks = self.state.element_marks
        return marks.get("water", 0) + marks.get("wood", 0) > 0

    def do_perform(self) -> None:
        if self.in_break_window():
            # 失衡期只有几秒增伤：只打出手最快的两下（E 180% + R 1170%），
            # 不蓄力也不补普攻，把场子交回站场输出。
            e_ok = self.cast_skill("e", require_confirm=True)
            r_ok = self.cast_skill("r")
            q_ok = self.cast_skill("q")
            self.task.log_info(
                f"{TAG} abby: boss broken -> e/r/q only, "
                f"e={'sent' if e_ok else 'cd'} r={'sent' if r_ok else 'none'} "
                f"q={'sent' if q_ok else 'none'}, yield field")
            return

        if self.in_fury():
            # 狂暴期目标是尽快打空架势槽：第三型 > 其他一切，普攻只打够派生段数。
            with self.combat.uninterruptible(block=InterruptKind.NONE, switch=True):
                e_ok = self.cast_skill("e", require_confirm=True)
                if e_ok:
                    self.sleep(self.E_TO_HEAVY_DELAY)
                self._third_form(self.FURY_TAPS, self.HEAVY_DOWN_TIME)
                r_ok = self.cast_skill("r")
                q_ok = self.cast_skill("q")
            self.task.log_info(
                f"{TAG} abby fury: e={'sent' if e_ok else 'cd'} "
                f"r={'sent' if r_ok else 'none'} q={'sent' if q_ok else 'none'} "
                f"next_e_in={self.skill_cd_remaining('e'):.1f}s")
            return

        if not self.cast_skill("e", require_confirm=True):
            # E 没放出来（通常是被切入动画吃掉）：协技刚触发时长按仍可派生特殊
            # 第三型；否则至少打一发第三型，再放 R/Q 收场。
            self.task.log_info(
                f"{TAG} abby combo: E not cast (cd {self.skill_cd_remaining('e'):.1f}s) -> heavy/r/q")
            with self.combat.uninterruptible(block=InterruptKind.NONE, switch=True):
                assist = self.assist_ready(self.task.frame)
                self._third_form(self.FURY_TAPS if assist else self.PRE_HEAVY_ATTACKS,
                                 self.HEAVY_DOWN_TIME)
                r_ok = self.cast_skill("r")
                q_ok = self.cast_skill("q")
            self.task.log_info(
                f"{TAG} abby combo: no-E route assist={'yes' if assist else 'no'} "
                f"r={'sent' if r_ok else 'none'} q={'sent' if q_ok else 'none'} "
                f"marks={'yes' if self._has_mark() else 'no'}")
            return

        e_done = self.task.active_time()
        self.task.log_info(
            f"{TAG} abby combo: E confirmed, assist="
            f"{'ready' if self.assist_ready(self.task.frame) else 'cd'}, "
            f"wait {self.E_TO_HEAVY_DELAY:.2f}s -> {self.PRE_HEAVY_ATTACKS} taps "
            f"-> heavy {self.HEAVY_DOWN_TIME:.2f}s (third form)")
        with self.combat.uninterruptible(block=InterruptKind.NONE, switch=True):
            self.sleep(self.E_TO_HEAVY_DELAY)
            # 印记先给第三型：末段超限 + 大量架势伤害，还能拿 2 层「趁胜追击」。
            if not self._third_form(self.PRE_HEAVY_ATTACKS, self.HEAVY_DOWN_TIME):
                # 被打断也要把 Q 放掉：Q 有独立充能，压着不用就是浪费。
                q_ok = self.cast_skill("q")
                self.task.log_info(
                    f"{TAG} abby combo: heavy interrupted "
                    f"{self.task.active_time() - e_done:.2f}s after E, drop r/attacks, "
                    f"q={'sent' if q_ok else 'none'}")
                return
            # R 1170% + 敌方受伤 +15%（20s）；印记多半已被第三型吃完。
            r_ok = self.cast_skill("r")
            if r_ok:
                self.wait_action(0.3)
            # 第二发第三型吃完 R 的增伤，最后才按 Q 收场。
            self._third_form(self.PRE_HEAVY_ATTACKS, self.HEAVY_AFTER_TAP)
            q_ok = self.cast_skill("q")
        self.task.log_info(
            f"{TAG} abby combo: total={self.task.active_time() - e_done:.2f}s "
            f"r={'sent' if r_ok else 'none'} q={'sent' if q_ok else 'none'} "
            f"next_e_in={self.skill_cd_remaining('e'):.1f}s")


class AnaisPlan(_PlanChar, Anais):
    """2 号位是辅助：E 转好才上场，放完 E → R → Q 就撤。"""

    # 星鸣技 24s 冷却，136% 光伤、治疗全队 6%、1 枚光印记、全队攻击 +8%（24s）。
    SKILL_CD = {"e": 24.0}
    # 星协技离场触发，主控攻击力 +8%（24s）。所以她放完要立刻切走。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "out"
    RETURN_INTERVAL = 24.0
    # 离场协技不构成上场理由，只在 E 就绪时申请。
    ENTER_ON_ASSIST = False
    SKILL_SETTLE = 0.45
    # R 消耗 1 枚光/地印记 → 全队重击伤害 +15%（24s）。
    MARK_ELEMENTS = ("light", "earth")

    def get_switch_priority(self, current_char: BaseChar | None = None) -> int:
        """E 转好 → HIGH；都没有 → NO。失衡期一律让给站场输出。"""
        if self.in_break_window():
            return SwitchPriority.NO
        last = self.last_switch_in_time
        if last >= 0 and self.task.active_time() - last < self.RETURN_INTERVAL:
            return SwitchPriority.NO
        if self.skill_off_cooldown("e"):
            return SwitchPriority.HIGH
        if self.ENTER_ON_ASSIST and self.assist_ready(self.task.frame):
            return SwitchPriority.NORMAL
        return SwitchPriority.NO

    def has_mark(self, gained_by_e: bool = False) -> bool:
        """R 的前置：有对应属性印记。E 刚确认放出时直接算有。"""
        if not self.MARK_ELEMENTS or gained_by_e:
            return True
        return any(self.state.element_marks.get(element, 0) > 0 for element in self.MARK_ELEMENTS)

    def do_perform(self) -> None:
        # E 的确认必须等演出：切入动画会吃掉按键；如果「发出去就算成功」，
        # R 会以为有光印记而空放。
        e_ok = self.cast_skill("e", require_confirm=True, settle=self.SKILL_SETTLE)
        has_mark = self.has_mark(e_ok)
        r_ok = self.cast_skill("r") if has_mark else False
        q_ok = self.cast_skill("q")
        self.task.log_info(
            f"{TAG} anais: e={'sent' if e_ok else 'none'} r={'sent' if r_ok else 'none'} "
            f"q={'sent' if q_ok else 'none'} mark={'yes' if has_mark else 'no'} "
            f"assist={'ready' if self.assist_ready(self.task.frame) else 'cd'} "
            f"next_e_in={self.skill_cd_remaining('e'):.1f}s")
        if not (e_ok or r_ok or q_ok):
            # 全在冷却：别在场上空转，让调度器有机会换人。
            self.wait_action(0.35)


class ShallePlan(_PlanChar, Shalle):
    """3 号位是站场输出：E/R 之后满蓄投枪，其余时间普攻填充。"""

    # 星鸣技 16s 冷却，460% 光伤并把目标拉到近身，「勇毅」8s。
    SKILL_CD = {"e": 16.0}
    # 星协技入场触发，260% 光伤，可直接接普攻第五段。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "in"
    # E 16s 一转，留 4s 给这套约 10s 的连招。
    RETURN_INTERVAL = 14.0

    # 满蓄投枪：按太短会变成普通突刺（50%），3.6s 是实测值。
    HEAVY_DOWN_TIME = 3.6
    HEAVY_SETTLE = 0.35
    # E 的施放确认早于演出结束，立刻长按会被演出吃掉（实机反复调到 0.7s 才稳）。
    E_TO_HEAVY_DELAY = 0.7
    # 投枪前补的普攻段数：技能后直接第五段，2 段到第六段，拿第 2 枚水印记。
    MARK_ATTACKS = 2
    # 收尾普攻：打到第六段再领一次「勇毅」，留给下一轮进场。
    CLOSING_TAPS = 8
    NO_ENEMY_ABORT = 1.0

    def get_switch_priority(self, current_char: BaseChar | None = None) -> int:
        """站场位：优先级 NORMAL，随调度器按「最久没上场」轮换，不做冷却门控。"""
        return SwitchPriority.NORMAL

    def _throw(self) -> bool:
        return self.hold_attack(self.HEAVY_DOWN_TIME, settle=self.HEAVY_SETTLE,
                                stop_without_enemy=self.NO_ENEMY_ABORT)

    def _marks_ready(self) -> bool:
        """2 枚水 或 2 枚光：+300% 的硬性条件，只用于日志（印记读数切人后滞后一帧）。"""
        marks = self.state.element_marks
        return marks.get("water", 0) >= 2 or marks.get("light", 0) >= 2

    def do_perform(self) -> None:
        # E 必须确认图标熄灭才认为放出来：误判一次就是一整套 3.6s 的空蓄力。
        if not self.cast_skill("e", require_confirm=True):
            self.task.log_info(
                f"{TAG} shalle: E not cast (cd {self.skill_cd_remaining('e'):.1f}s) -> r/throw/q")
            # R 自己也给 8s「勇毅」，所以即使没有 E 也应该投一枪。
            with self.combat.uninterruptible(block=InterruptKind.NONE, switch=True):
                r_ok = self.cast_skill("r")
                if r_ok:
                    self.wait_action(0.2)
                    self.tap_attack(self.MARK_ATTACKS)
                    self._throw()
                # 普攻先打满（第六段给「勇毅」+ 1 枚水印记），Q 留到最后。
                self.tap_attack(self.CLOSING_TAPS)
                q_ok = self.cast_skill("q")
            self.task.log_info(
                f"{TAG} shalle: r={'sent' if r_ok else 'none'} q={'sent' if q_ok else 'none'} "
                f"marks={'yes' if self._marks_ready() else 'no'}")
            return

        with self.combat.uninterruptible(block=InterruptKind.NONE, switch=True):
            self.sleep(self.E_TO_HEAVY_DELAY)
            e_done = self.task.active_time()
            # 先补两段普攻：第 2 枚水印记 + 勇毅刷新，投枪才能吃到 +300%。
            self.tap_attack(self.MARK_ATTACKS)
            self.task.log_info(
                f"{TAG} shalle combo: {self.task.active_time() - e_done:.2f}s after E, "
                f"marks={'ready' if self._marks_ready() else 'unknown'} "
                f"-> throw {self.HEAVY_DOWN_TIME:.2f}s")
            if not self._throw():
                q_ok = self.cast_skill("q")
                self.task.log_info(
                    f"{TAG} shalle combo: throw interrupted after E, drop r, "
                    f"q={'sent' if q_ok else 'none'}")
                return
            r_ok = self.cast_skill("r")
            if r_ok:
                # R 刷新勇毅 8s；水印记没有被投枪消耗，第二枪照样吃 +300%。
                self.wait_action(0.4)
                self.tap_attack(self.MARK_ATTACKS)
                self._throw()
            # R 没能量（最常见）：不追第二枪——窗口外的投枪只有 350%，
            # 比普攻六段的 441% 还低。改为把普攻打满，为下一轮留起手条件。
            self.tap_attack(self.CLOSING_TAPS)
            q_ok = self.cast_skill("q")
        self.task.log_info(
            f"{TAG} shalle combo: r={'sent' if r_ok else 'none'} q={'sent' if q_ok else 'none'} "
            f"marks={'ready' if self._marks_ready() else 'unknown'} "
            f"next_e_in={self.skill_cd_remaining('e'):.1f}s")


class OkapScheduler(DefaultScheduler):
    """艾妮丝起手加增益，之后按优先级轮换，夏儿兜底站场。

    破盾交给官方 `CombatPolicy.auto_break_shield`（按 F 与破盾后补刀都在官方
    `combat.try_break_shield` 里）；闪避/格挡用 `auto_dodge`/`auto_parry`
    的默认值，跟随用户在设置里的开关。
    """

    policy = CombatPolicy(auto_break_shield=True)
    # 站场角色的 E 还剩这么多秒就绪时先不切人：切走再切回来会白丢一整个 E。
    FIELD_HOLD_WINDOW = 4.0

    def __init__(self, combat) -> None:
        super().__init__(combat)
        self.anais = combat.has_char(Anais)
        self.abby = combat.has_char(Abby)
        self.shalle = combat.has_char(Shalle)
        combat.task.log_info(
            f"{TAG} scheduler: 艾妮丝={'有' if self.anais else '无'} "
            f"阿比={'有' if self.abby else '无'} 夏儿={'有' if self.shalle else '无'}")

    def step(self) -> None:
        combat = self.combat
        current = combat.get_current_char()
        if current is None:
            combat.raise_not_in_combat("cannot find current char")
        if self._opening:
            self._opening = False
            opener = self.choose_opener(current)
            if opener is not current:
                combat.switch_to(opener)
                return
        current.perform()
        if not combat.state.active or combat.get_current_char() is not current:
            return
        target = self.choose_switch_target(current)
        if target is not None and self._hold_field_for_skill(current, target):
            target = None
        if target is None:
            combat.sleep(0.1)
            return
        combat.task.log_info(
            f"{TAG} switch: {current.name} -> {target.name} "
            f"at t={combat.task.active_time() - combat.state.started_at:.2f}s")
        combat.switch_to(target)

    def choose_opener(self, current: BaseChar) -> BaseChar:
        """开场先切辅助位艾妮丝放技能加 buff，之后交回常规轮换。"""
        buff = self.anais
        if buff is not None and buff is not current:
            return buff
        return super().choose_opener(current)

    def _field_holder(self) -> BaseChar | None:
        """默认站场角色：谁都没技能可放时，由她留在场上一直平 A。"""
        return self.shalle

    def _hold_field_for_skill(self, current: BaseChar, target: BaseChar | None = None) -> bool:
        """站场角色的 E 马上就好时先留在场上，别为了切人把这一套技能让掉。

        MUST 级请求（狂暴期的阿比）不受这条约束：破盾收益比一个 E 大。
        """
        if current is not self._field_holder():
            return False
        if target is not None and target.get_switch_priority(current_char=current) >= SwitchPriority.MUST:
            return False
        remaining = getattr(current, "skill_cd_remaining", None)
        if remaining is None:
            return False
        left = remaining("e")
        return 0.0 < left <= self.FIELD_HOLD_WINDOW

    def choose_switch_target(self, current: BaseChar) -> BaseChar | None:
        """优先级最高的一组里，先选冷却已结束、最久未上场的，平局按槽位。

        未绑定头像的槽位不参与候选：它恒返回 NORMAL，两边互相候选就会变成
        每 0.6s 切一次的死循环，人站着不动。
        """
        candidates = []
        frame = self.combat.task.frame
        for char in self.combat.chars:
            if char is current or char.char_name == "BaseChar":
                continue
            priority = char.get_switch_priority(current_char=current)
            if priority > SwitchPriority.NO:
                assist_bonus = (getattr(char, "ASSIST_TRIGGER", "") == "in"
                                and char.assist_ready(frame))
                rank = (-priority, not assist_bonus, self.combat.on_switch_cooldown(char),
                        char.last_switch_in_time, char.index)
                candidates.append((rank, char))
        if candidates:
            return min(candidates, key=lambda candidate: candidate[0])[1]
        holder = self._field_holder()
        if holder is not None and holder is not current and holder.char_name != "BaseChar":
            return holder
        return None

    def try_break_shield(self) -> bool:
        """破盾交给官方实现（按 F + 窗口内重试）。"""
        return self.combat.try_break_shield()
