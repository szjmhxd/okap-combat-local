"""角色打法模板：把「战斗定位（标签）」翻译成上场时机与出手顺序。

标签取自 `角色战斗定位与技能总表.xlsx`，按实战玩法分三档：

- 辅助位：己方增益 / 印记添加 / 敌方减益 / 生存治疗 / 生存防御
  → ``SupportChar``：技能转好才上场，放完就交回调度器（放完技能就撤）。
- 爆发位：爆发输出，且没有「持续输出」
  → ``BurstChar``：E 转好才上场，打完一套交场，不赖在场上。
- 站场位：持续输出 / 普攻伤害 / 重击伤害 / 印记超限 / 调谐消耗 / 架势破坏
  → 直接继承 ``BaseChar``（优先级 NORMAL），随调度器轮换、技能好了就打。

「分类」列（赋予 / 猛攻 / 爆发 / 增幅 / 破坏）和实战定位经常对不上——兰香子
分类写「增幅」但标签是纯输出，枫糖分类写「增幅」却是己方增益 + 普攻伤害。
所以这里只认标签，不认分类列。

模块名以下划线开头，``CharFactory`` 会跳过它，不会变成一个可选角色。
"""

from src.char.base_char import BaseChar, SwitchPriority


class SupportChar(BaseChar):
    """辅助位：技能转好才申请上场，放完 E/R/Q 立刻交回调度器。

    子类按需覆盖：
      - ``MARK_ELEMENTS``：R 需要这些属性之一的印记才放（避免空放浪费增伤）。
      - ``after_cast_e`` / ``finish_casts``：技能之间的派生动作（重击、引爆等）。
    """

    # 辅助不当首发，让输出位先站住场。
    defer_opening = True
    # 出场间隔：默认按 E 的 24s 冷却留一点余量，冷却没好时上来只能空 A。
    RETURN_INTERVAL = 23.0
    # 技能确认放出后再等演出收尾，否则下一个键会被演出吃掉。
    SKILL_SETTLE = 0.45
    # R 消耗的印记属性；留空表示不看印记。
    MARK_ELEMENTS: tuple[str, ...] = ()
    # 只有离场协技就绪时也值得上来一趟（离场技本身带 buff/印记）。
    ENTER_ON_ASSIST = True

    def get_switch_priority(self, current_char: BaseChar | None = None) -> int:
        """技能转好 → HIGH；只有协技 → NORMAL；都没有 → NO。

        破盾失衡期一律不上场：那 4 秒是全队伤害最高的窗口，让给站场输出
        （一个辅助的 buff 在这些秒数里补不回被让掉的伤害）。
        """
        if self.combat.in_break_window():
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
        """R 前置条件：有对应属性印记。E 刚确认放出时直接算有。"""
        if not self.MARK_ELEMENTS or gained_by_e:
            return True
        return any(self.state.element_marks.get(element, 0) > 0 for element in self.MARK_ELEMENTS)

    def after_cast_e(self, e_ok: bool) -> None:
        """E 之后的派生动作（重击 / 引爆 / 防御姿态），默认不做。"""

    def after_cast_r(self, r_ok: bool) -> None:
        """R 之后的派生动作，默认不做。"""

    def finish_casts(self, e_ok: bool, r_ok: bool, q_ok: bool) -> None:
        """收尾（补几段平 A），默认不做。"""

    def do_perform(self) -> None:
        # 顺序固定为 E → R → Q：E 通常是产印记/加攻的那个，R 消耗印记，
        # Q 是星结合击（40% 左右），最后放不影响前两个的覆盖率。
        e_ok = self.cast_skill("e", require_confirm=True, settle=self.SKILL_SETTLE)
        self.after_cast_e(e_ok)
        r_ok = self.cast_skill("r") if self.has_mark(e_ok) else False
        if not r_ok and not self.has_mark(e_ok):
            self.task.log_info(f"{self.name} support: skip R, no mark {self.MARK_ELEMENTS}")
        self.after_cast_r(r_ok)
        q_ok = self.cast_skill("q")
        self.finish_casts(e_ok, r_ok, q_ok)
        self.task.log_info(
            f"{self.name} support: e={'sent' if e_ok else 'none'} "
            f"r={'sent' if r_ok else 'none'} q={'sent' if q_ok else 'none'} "
            f"assist={'ready' if self.assist_ready(self.task.frame) else 'cd'} "
            f"next_e_in={self.skill_cd_remaining('e'):.1f}s")
        if not (e_ok or r_ok or q_ok):
            # 全都在冷却：别在场上空转，让调度器有机会换人。
            self.wait_action(0.35)


class BurstChar(BaseChar):
    """爆发位：E 转好（或有入场协技）才申请上场，一套打完交场。

    和辅助的区别是它上场期间要打完整套连招、吃满伤害，不能放完技能就走；
    和站场位的区别是技能全在冷却时返回 NO，不占站场时间。
    """

    # 间隔留给子类按 E 冷却填；默认 0 表示只看技能冷却。
    RETURN_INTERVAL = 0.0
    ENTER_ON_ASSIST = True

    def get_switch_priority(self, current_char: BaseChar | None = None) -> int:
        last = self.last_switch_in_time
        if last >= 0 and self.task.active_time() - last < self.RETURN_INTERVAL:
            return SwitchPriority.NO
        if self.skill_off_cooldown("e"):
            return SwitchPriority.HIGH
        if self.ENTER_ON_ASSIST and self.assist_ready(self.task.frame):
            return SwitchPriority.HIGH
        return SwitchPriority.NO


class FieldChar(BaseChar):
    """站场位：优先级 NORMAL，随调度器按「最久没上场」轮换。

    没有技能可放时也留在场上打普攻/重击，所以不做 NO 门控；
    ``YIELD_ON_BREAK`` 给「连招太长、吃不满失衡窗口」的角色用。
    """

    YIELD_ON_BREAK = False

    def get_switch_priority(self, current_char: BaseChar | None = None) -> int:
        if self.YIELD_ON_BREAK and self.combat.in_break_window():
            return SwitchPriority.NO
        return SwitchPriority.NORMAL
