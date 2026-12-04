"""红宝石 · 5★ 火/雷 · 持续输出 / 印记超限 / 普攻伤害（分类：猛攻）。

她的输出循环是「弹药制」：重击补 1 发弹药，强化普攻把弹药打出去，E 和 R 消耗
火/雷印记转成超限伤害。星赐每次强化普攻叠 1 层「红温」（暴击率 +4%、普攻伤害 +4%，
至多 6 层），所以站场越久越强——按持续输出处理，不设上场门控。
"""

from src.char._roles import FieldChar


class Ruby(FieldChar):
    display_name = "红宝石"

    # 星鸣技「艺术的舞曲」：16s 冷却，143% 火伤，可消耗 1 枚火印记转超限伤害。
    SKILL_CD = {"e": 16.0}
    # 星协技「一瞬的灼热」：入场触发，240% 火伤 + 可消耗 1 枚雷印记转超限。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "in"

    # 重击「补充 1 发弹药」：短按即可，别按成长按蓄力。
    RELOAD_DOWN_TIME = 0.4
    RELOAD_SETTLE = 0.25
    # 强化普攻连段：保持长按可自动连续施放，至多 12 连段。
    # 实机如果只打出一两段就停，说明按住时长不够，往上调。
    AUTO_HOLD = 2.2
    # 弹药打空后长按是普通三段普攻，收益很低；收尾只补几拍。
    FINISH_TAPS = 4
    NO_ENEMY_ABORT = 1.0

    def _reload(self) -> bool:
        """重击补弹药，顺带拿 1 枚火印记和 1 层「红温」。"""
        return self.hold_attack(self.RELOAD_DOWN_TIME, settle=self.RELOAD_SETTLE,
                                stop_without_enemy=self.NO_ENEMY_ABORT)

    def _spray(self) -> bool:
        """长按把弹药倾泻出去（强化普攻连段）。"""
        return self.hold_attack(self.AUTO_HOLD, stop_without_enemy=self.NO_ENEMY_ABORT)

    def do_perform(self) -> None:
        # 节奏：补弹 → 连段 → E（火印记超限）→ 补弹 → 连段 → R（雷+火超限、无限弹药）→ 连段。
        # R 的「无限弹药 5~10s」必须配一次长按才有意义，所以 R 后面一定跟一发 _spray。
        self._reload()
        self._spray()
        e_ok = self.cast_skill("e", require_confirm=True, settle=0.35)
        self._reload()
        self._spray()
        r_ok = self.cast_skill("r")
        if r_ok:
            self.wait_action(0.4)
            self._spray()
        q_ok = self.cast_skill("q")
        self.normal_attack(self.FINISH_TAPS)
        self.task.log_info(
            f"ruby field: e={'sent' if e_ok else 'none'} r={'sent' if r_ok else 'none'} "
            f"q={'sent' if q_ok else 'none'} next_e_in={self.skill_cd_remaining('e'):.1f}s")
