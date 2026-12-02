from src.char.base_char import BaseChar, SwitchPriority


class Anais(BaseChar):
    display_name = "艾妮丝"
    # 星鸣技「不许捣乱哦」：说明冷却 24s，163% 光伤、治疗全队、产 1 枚光印记，
    # 全队攻击 +8% 持续 24s。切换主控不打断。
    SKILL_CD = {"e": 24.0}
    # 星协技「后勤保障」：离场触发，主控攻击 +8% 持续 24s。所以她放完技能要立刻切走。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "out"
    # 辅助只负责放技能，不占场平 A。最短出场间隔略大于 E 的 24.5s 内部冷却。
    RETURN_INTERVAL = 23.0

    def get_switch_priority(self, current_char: BaseChar | None = None) -> int:
        """E 转好才上场：她是唯一的攻击增益来源，空手出场只会占用站场时间。

        破盾失衡期（×150% 增伤）一律不上场，包括原本的「离场协技续 +8% 攻」那条
        例外。原因是这两个乘区差一个数量级：失衡窗口里让出 1 秒给辅助，夏儿就少
        打 1×1.5 的伤害；而 +8% 攻在 4 秒窗口里只值 4×1.5×0.08≈0.48。更关键的是
        E 冷却 24s、增益正好持续 24s，覆盖率本来就接近 100%，提前 1.3 秒续上只是
        把 24s 周期整体平移，长期不产生额外覆盖。所以这条窗口只让给夏儿。
        """
        if self.combat.in_break_window():
            return SwitchPriority.NO
        last = self.last_switch_in_time
        if last >= 0 and self.task.active_time() - last < self.RETURN_INTERVAL:
            return SwitchPriority.NO
        if self.skill_off_cooldown("e"):
            return SwitchPriority.HIGH
        return SwitchPriority.NO

    def do_perform(self) -> None:
        # 顺序不能反：E 先产 1 枚光印记，R 消耗光印记才会给全队重击 +15%。
        # 没有印记时 R 只是一段伤害，重击增伤会白白浪费，所以等有印记再放。
        #
        # E 必须确认 + 等演出：切入瞬间的切换动画会吃掉按键，而旧写法「发出去就算
        # 成功」会让 has_mark 误判为真，于是 R 放出来了、E 根本没出——实机看到的就是
        # 「切艾妮丝直接 R、没有 E」。settle 让 R 等 E 的收招结束再发。
        e_ok = self.cast_skill("e", require_confirm=True, settle=0.45)
        has_mark = e_ok or self.state.element_marks.get("light", 0) > 0
        r_ok = self.cast_skill("r") if has_mark else False
        if not has_mark:
            self.task.log_info("anais: skip R, no light mark -> would lose heavy +15%")
        q_ok = self.cast_skill("q")
        # 三个都放不出来就交回调度器切夏儿，避免辅助位空 A。
        self.task.log_info(
            f"anais perform: e={'sent' if e_ok else 'none'} r={'sent' if r_ok else 'none'} "
            f"q={'sent' if q_ok else 'none'} mark={'yes' if has_mark else 'no'} "
            f"assist={'ready' if self.assist_ready(self.task.frame) else 'cd'} "
            f"next_e_in={self.skill_cd_remaining('e'):.1f}s")
