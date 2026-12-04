"""艾妮丝 · 4★ 光/地 · 己方增益 / 生存治疗（分类：赋予）。

全队攻击 +8%（24s）+ 持续治疗，是标准辅助位：E 转好才上来，放完 E → R → Q 就撤。
R 必须先有光印记（E 给 1 枚）才放，否则只打一段伤害、白丢全队重击 +15%。
"""

from src.char._roles import SupportChar


class Anais(SupportChar):
    display_name = "艾妮丝"

    # 星鸣技「不许捣乱哦」：24s 冷却，136% 光伤、治疗全队 6%、1 枚光印记，
    # 全队攻击力 +8%（24s）。
    SKILL_CD = {"e": 24.0}
    # 星协技「后勤保障」：离场触发，主控攻击力 +8%（24s）。所以她放完要立刻切走。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "out"
    # E 的 24s 冷却 + 演出，留 1s 余量。
    RETURN_INTERVAL = 23.0
    # R「治疗时间到」消耗光/地印记，换成全队重击伤害 +15%（24s）。
    MARK_ELEMENTS = ("light", "earth")

    def do_perform(self) -> None:
        # E 的确认必须等演出：切入动画会吃掉按键，如果「发出去就算成功」，
        # R 会以为有光印记而空放（实机见过「切艾妮丝直接 R、没有 E」）。
        e_ok = self.cast_skill("e", require_confirm=True, settle=0.45)
        has_mark = self.has_mark(e_ok)
        r_ok = self.cast_skill("r") if has_mark else False
        if not has_mark:
            self.task.log_info("anais: skip R, no mark -> would lose heavy +15%")
        q_ok = self.cast_skill("q")
        self.task.log_info(
            f"anais support: e={'sent' if e_ok else 'none'} r={'sent' if r_ok else 'none'} "
            f"q={'sent' if q_ok else 'none'} mark={'yes' if has_mark else 'no'} "
            f"assist={'ready' if self.assist_ready(self.task.frame) else 'cd'} "
            f"next_e_in={self.skill_cd_remaining('e'):.1f}s")
        if not (e_ok or r_ok or q_ok):
            self.wait_action(0.35)
