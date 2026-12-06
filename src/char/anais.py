"""艾妮丝 · 4★ 光/地 · 己方增益 / 生存治疗（分类：赋予）。

标准辅助位：E 转好才上来，放完 E → R → Q 就撤，靠离场星携技给主控攻击 +8%。

两个细节：

1. **星携技是「离场时触发」**，和「这次上场」没有关系。所以不能拿
   ``assist_ready`` 当上场的申请理由——那读的是「我现在切走会不会触发」，
   只会造成「协技好了、E 还差 1 秒 → 上来放个 Q 被换走」的空转切换
   （实机 18:04:06 那条只待了 1.3 秒的切换就是这个）。改为只认 E 冷却。

2. **R 的前提是「E 确认放出」而不是「图标亮」**。E 的确认必须等演出走完，
   否则切入动画吃掉按键时 R 会以为有光印记而空放（实机见过「切艾妮丝直接 R」）。
   E 没放出来时只有身上本来就留着印记才补 R；R 的 280% + 20 秒持续治疗
   本身不看印记，但那段时间按键同样容易被演出吃掉，所以不硬发。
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
    # E 的 24s 冷却 + 0.5s 施放占用，铺满整个循环。
    RETURN_INTERVAL = 24.0
    # 离场协技不构成上场理由，只在 E 就绪时申请。
    ENTER_ON_ASSIST = False
    # R「治疗时间到」消耗 1 枚光/地印记 → 全队重击伤害 +15%（24s）。
    MARK_ELEMENTS = ("light", "earth")

    def do_perform(self) -> None:
        # E 的确认必须等演出：切入动画会吃掉按键，如果「发出去就算成功」，
        # R 会以为有光印记而空放（实机见过「切艾妮丝直接 R、没有 E」）。
        e_ok = self.cast_skill("e", require_confirm=True, settle=0.45)
        # E 确认了 → 刚拿到 1 枚光印记，R 一定吃掉它换「全队重击 +15%」。
        # E 没确认（按键被演出吃掉）→ 只有身上本来就留着印记才放 R；
        # 否则 R 会空消耗一枚来路不明的印记，而且这段时间的按键同样容易被吃。
        has_mark = self.has_mark(e_ok)
        r_ok = self.cast_skill("r") if has_mark else False
        q_ok = self.cast_skill("q")
        self.task.log_info(
            f"anais support: e={'sent' if e_ok else 'none'} r={'sent' if r_ok else 'none'} "
            f"q={'sent' if q_ok else 'none'} "
            f"mark={'yes' if has_mark else 'no'} "
            f"assist={'ready' if self.assist_ready(self.task.frame) else 'cd'} "
            f"next_e_in={self.skill_cd_remaining('e'):.1f}s")
        if not (e_ok or r_ok or q_ok):
            # 全都在冷却：别在场上空转，让调度器有机会换人。
            self.wait_action(0.35)
