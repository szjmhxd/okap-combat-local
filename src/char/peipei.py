"""佩佩 · 5★ 地/光 · 持续输出 / 调谐消耗（分类：爆发）。

战斗定位是持续输出，所以不做「打完就走」：站场用普攻四段续印记，E/R 开的
「阴阳聚气」窗口里插强化重击。真正的伤害在于用重击把地/光印记消耗成超限伤害。
"""

from src.char._roles import FieldChar


class Peipei(FieldChar):
    display_name = "佩佩"

    # 星鸣技「聚阴纳阳」：12s 冷却，180% 地 + 180% 光、1 枚地印记，
    # 并给「阴阳聚气」15s —— 重击变强化重击（875% 地 + 570% 光，至多四段）。
    SKILL_CD = {"e": 12.0}
    # 星协技「侠佩掌」：入场触发，250% 地伤 + 1 枚地印记。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "in"

    # 强化重击是「长按至出现闪光后松开」，没有闪光识别，用固定蓄力时间代替。
    # 实机如果没变成强化重击（伤害明显是 60% 那档），先把这个值往上调。
    HEAVY_CHARGE = 1.0
    HEAVY_SETTLE = 0.3
    # 「阴阳聚气」15s，HUD 上没有标识，只能按施放时刻自算窗口。
    EMPOWER_DURATION = 15.0
    # 普攻四段能续地/光印记，2 枚以上时地伤 +20%。
    FINISH_TAPS = 4
    # 蓄力中连续这么久看不到血条就松手（目标已被清掉）。
    NO_ENEMY_ABORT = 1.0

    _empowered_until = -1.0

    def _empowered(self) -> bool:
        return self.task.active_time() < self._empowered_until

    def _open_empower(self) -> None:
        self._empowered_until = self.task.active_time() + self.EMPOWER_DURATION

    def _heavy(self) -> bool:
        """只在「阴阳聚气」窗口里打重击：普通重击只有 60%，不如直接普攻。"""
        if not self._empowered():
            return False
        return self.hold_attack(self.HEAVY_CHARGE, settle=self.HEAVY_SETTLE,
                                stop_without_enemy=self.NO_ENEMY_ABORT)

    def do_perform(self) -> None:
        # E 和 R 各开一次 15s 窗口，所以「重击 → 技能 → 重击」交替插入：
        # 每一发强化重击都落在刚刷新的窗口里，不会白打普通重击。
        self._heavy()
        e_ok = self.cast_skill("e", require_confirm=True, settle=0.4)
        if e_ok:
            self._open_empower()
        self._heavy()
        r_ok = self.cast_skill("r")
        if r_ok:
            self._open_empower()
            self.wait_action(0.3)
            self._heavy()
        q_ok = self.cast_skill("q")
        self.normal_attack(self.FINISH_TAPS)
        self.task.log_info(
            f"peipei field: e={'sent' if e_ok else 'none'} r={'sent' if r_ok else 'none'} "
            f"q={'sent' if q_ok else 'none'} empower={'on' if self._empowered() else 'off'} "
            f"next_e_in={self.skill_cd_remaining('e'):.1f}s")
