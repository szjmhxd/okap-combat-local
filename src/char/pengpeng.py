"""芃芃 · 4★ 火/地 · 持续输出 / 普攻伤害（分类：增幅）。

分类列写「增幅」，但标签是纯输出向，所以按站场处理。循环是「普攻四段垫底 →
长按派生重击」，派生重击会强化下一次 E（2 枚地印记 + 全队火/地伤害 +10%）、
全队回 2 点星决蓄能，并让 E 的冷却少 1 秒。R 直接给全队火/地伤害 +20%（24s）。
所以顺序必须是「先派生重击、再放 E」，反过来强化就吃不到。
"""

from src.char._roles import FieldChar


class Pengpeng(FieldChar):
    display_name = "芃芃"

    # 星鸣技「蛟龙戏珠」：20s 冷却，165% 火伤、1 枚地印记；
    # 被派生重击强化后变 2 枚地印记 + 全队火/地伤害 +10%（24s）。
    SKILL_CD = {"e": 20.0}
    # 星协技「来打我啊！」：离场触发，120% 火伤 + 1 枚地印记。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "out"

    # 派生重击由「普攻第四段长按」触发，没有蓄力条，按固定时长。
    DERIVED_HEAVY = 0.9
    HEAVY_SETTLE = 0.3
    NO_ENEMY_ABORT = 1.0

    def _empowered_heavy(self) -> bool:
        """普攻四段后的派生重击：强化 E、回能量、减 E 冷却。"""
        return self.hold_attack(self.DERIVED_HEAVY, settle=self.HEAVY_SETTLE,
                                stop_without_enemy=self.NO_ENEMY_ABORT)

    def do_perform(self) -> None:
        self.normal_attack(4)
        self._empowered_heavy()
        e_ok = self.cast_skill("e", require_confirm=True, settle=0.4)
        r_ok = self.cast_skill("r")
        if r_ok:
            self.wait_action(0.3)
        # 第二轮：普攻四段 + 派生重击，把 E 的 20s 冷却用普攻填满。
        self.normal_attack(4)
        self._empowered_heavy()
        q_ok = self.cast_skill("q")
        self.task.log_info(
            f"pengpeng field: e={'sent' if e_ok else 'none'} r={'sent' if r_ok else 'none'} "
            f"q={'sent' if q_ok else 'none'} next_e_in={self.skill_cd_remaining('e'):.1f}s")
