"""姬瑟贝露 · 5★ 雷/暗 · 持续输出 / 架势破坏 / 重击伤害（分类：破坏）。

她是「重击派生」型破盾手：普攻第 2/3 段后可派生重击第二型（195%，满蓄消耗
1 枚雷/暗印记 → 超限 + 「怪力」全队架势破坏 +30%，12s），第 4/5 段后可派生
第三型（290%，消耗至多 2 枚印记）。E（16s）给 1 雷 + 1 暗印记且之后重击必定
是第二型；R 之后重击必定是第三型。所以顺序是「普攻垫段数 → 重击 → 技能 → 重击」。
"""

from src.char._roles import FieldChar


class Cathbelle(FieldChar):
    display_name = "姬瑟贝露"

    # 星鸣技「女仆的问候礼」：16s 冷却，310% 雷伤，命中后 1 枚雷 + 1 枚暗印记。
    SKILL_CD = {"e": 16.0}
    # 星协技「女仆的心得」：入场触发，258% 雷伤，长按可派生重击第二型。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "in"

    # 第二型满蓄命中才给「怪力」，蓄力不能太短。
    HEAVY_2_CHARGE = 1.2
    # 第三型伤害更高、可蓄力更久，按 1.6s。
    HEAVY_3_CHARGE = 1.6
    HEAVY_SETTLE = 0.3
    NO_ENEMY_ABORT = 1.0

    def _heavy(self, duration: float) -> bool:
        return self.hold_attack(duration, settle=self.HEAVY_SETTLE,
                                stop_without_enemy=self.NO_ENEMY_ABORT)

    def do_perform(self) -> None:
        # 普攻 2/3 段垫出第二型的派生条件，满蓄拿「怪力」给全队加破盾效率。
        self.normal_attack(3)
        self._heavy(self.HEAVY_2_CHARGE)
        e_ok = self.cast_skill("e", require_confirm=True, settle=0.4)
        if e_ok:
            # E 之后重击必定派生第二型，再多一层「怪力」。
            self._heavy(self.HEAVY_2_CHARGE)
        r_ok = self.cast_skill("r")
        if r_ok:
            # R 之后重击必定派生第三型（伤害最高那档）。
            self.wait_action(0.35)
            self._heavy(self.HEAVY_3_CHARGE)
        # 普攻 4/5 段再垫一次第三型的派生条件。
        self.normal_attack(5)
        self._heavy(self.HEAVY_3_CHARGE)
        q_ok = self.cast_skill("q")
        self.task.log_info(
            f"cathbelle field: e={'sent' if e_ok else 'none'} r={'sent' if r_ok else 'none'} "
            f"q={'sent' if q_ok else 'none'} next_e_in={self.skill_cd_remaining('e'):.1f}s")
