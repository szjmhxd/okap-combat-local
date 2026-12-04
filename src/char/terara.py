"""忒拉拉 · 4★ 火/风 · 持续输出 / 印记超限 / 重击伤害（分类：猛攻）。

她的循环围着「炽腾」转：E 和 R 都会给「炽腾」（15s），炽腾期间长按攻击可派生
重击（360% 火伤、每击回自身 2% 攻击力的血、可消耗 1 枚火印记转超限）。
普攻第五段命中也会消耗火印记转超限并重新拿到炽腾。星赐在获得炽腾时回 3 点
星决蓄能并给 30% 防御，所以 E/R 一好就放，不用攒。
"""

from src.char._roles import FieldChar


class Terara(FieldChar):
    display_name = "忒拉拉"

    # 星鸣技「跃空行枪」：16s 冷却，144% 火伤、1 枚火印记、「炽腾」15s。
    SKILL_CD = {"e": 16.0}
    # 星协技「奔野之狼」：入场触发，144% 火伤 + 炽腾 + 1 枚火印记。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "in"

    # 派生重击：保持长按会增加时长与段数，2.6s 是打满的估算值。
    DERIVED_HEAVY = 2.6
    HEAVY_SETTLE = 0.3
    NO_ENEMY_ABORT = 1.0

    def _derived_heavy(self) -> bool:
        """炽腾期间的长按派生重击（边打边回血）。"""
        return self.hold_attack(self.DERIVED_HEAVY, settle=self.HEAVY_SETTLE,
                                stop_without_enemy=self.NO_ENEMY_ABORT)

    def do_perform(self) -> None:
        # E 给炽腾 → 立刻派生重击消耗火印记转超限；普攻五段再补一层炽腾。
        e_ok = self.cast_skill("e", require_confirm=True, settle=0.4)
        if e_ok:
            self._derived_heavy()
        self.normal_attack(5)
        r_ok = self.cast_skill("r")
        if r_ok:
            self.wait_action(0.35)
            self._derived_heavy()
        q_ok = self.cast_skill("q")
        self.task.log_info(
            f"terara field: e={'sent' if e_ok else 'none'} r={'sent' if r_ok else 'none'} "
            f"q={'sent' if q_ok else 'none'} next_e_in={self.skill_cd_remaining('e'):.1f}s")
