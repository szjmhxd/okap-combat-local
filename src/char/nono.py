"""诺诺 · 4★ 地 · 持续输出 / 架势破坏 / 重击伤害（分类：破坏）。

破盾手：重击三段蓄力（195%、破韧 +1 级），第三段命中时消耗 1 枚地印记转超限、
并提高这次攻击的架势破坏效率。E（16s）给 1 枚地印记且之后普攻可派生重击第三段，
R 消耗至多 3 枚地印记转超限。所以节奏是「普攻垫 → 满蓄重击 → E → 满蓄重击」。
"""

from src.char._roles import FieldChar


class Nono(FieldChar):
    display_name = "诺诺"

    # 星鸣技「轰隆隆锤」：16s 冷却，210% 地伤、1 枚地印记，之后普攻可派生重击第三段。
    SKILL_CD = {"e": 16.0}
    # 星协技「嘭咚锤」：入场触发，115% 地伤、破韧 +1 级。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "in"

    # 三段蓄力的满蓄时间：按太短只有 75%/120% 那两档。
    FULL_CHARGE = 2.6
    HEAVY_SETTLE = 0.3
    NO_ENEMY_ABORT = 1.0

    def _charged_heavy(self) -> bool:
        return self.hold_attack(self.FULL_CHARGE, settle=self.HEAVY_SETTLE,
                                stop_without_enemy=self.NO_ENEMY_ABORT)

    def do_perform(self) -> None:
        # 普攻三段垫起派生条件，随后两次满蓄重击各消耗一次地印记转超限。
        self.normal_attack(3)
        self._charged_heavy()
        e_ok = self.cast_skill("e", require_confirm=True, settle=0.4)
        if e_ok:
            # E 之后普攻可派生第三段，但仍然靠长按蓄力把倍率打满。
            self._charged_heavy()
        r_ok = self.cast_skill("r")
        self.normal_attack(5)
        q_ok = self.cast_skill("q")
        self.task.log_info(
            f"nono field: e={'sent' if e_ok else 'none'} r={'sent' if r_ok else 'none'} "
            f"q={'sent' if q_ok else 'none'} next_e_in={self.skill_cd_remaining('e'):.1f}s")
