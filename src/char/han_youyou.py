"""寒悠悠 · 4★ 火/木 · 敌方减益 / 己方增益 / 印记添加（分类：增幅）。

三个标签都是辅助向：E 给敌方挂「焰火」（10s）、重击引爆叠「灼灼」（全队超限强度
+8%/层，2 层）、R 再叠 2 层并把全队超限强度拉到 +24%（15s）。她真正值钱的是这套
全队超限强度 buff，所以按「放完技能就撤」处理，不当站场输出用。
"""

from src.char._roles import SupportChar


class HanYouyou(SupportChar):
    display_name = "寒悠悠"

    # 星鸣技「花照夜」：24s 冷却，105% 火伤、给敌方挂「焰火」10s、1 枚火印记。
    SKILL_CD = {"e": 24.0}
    # 星协技「缚风烟」：离场触发，聚拢 130% 木伤 + 1 枚火印记 + 1 层「灼灼」。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "out"
    RETURN_INTERVAL = 22.0

    # 重击分两段：第一段 4×15%，第二段 6×15%；命中「焰火」目标会引爆并叠「灼灼」。
    # 没有蓄力条提示，按固定时长各打一段。
    HEAVY_DOWN_TIME = 1.3
    HEAVY_SETTLE = 0.3
    NO_ENEMY_ABORT = 1.0

    def _burst_heavy(self, rounds: int = 1) -> None:
        """重击引爆「焰火」：两段重击各打一次，命中被引爆的目标时叠「灼灼」。"""
        for _ in range(rounds):
            self.hold_attack(self.HEAVY_DOWN_TIME, settle=self.HEAVY_SETTLE,
                             stop_without_enemy=self.NO_ENEMY_ABORT)

    def after_cast_e(self, e_ok: bool) -> None:
        # 「焰火」只有 10s，E 一确认就立刻引爆（两段重击吃满引爆次数）。
        if e_ok:
            self._burst_heavy(2)

    def after_cast_r(self, r_ok: bool) -> None:
        # R 本身给 2 层「灼灼」，再补一段重击把增伤叠在同一段窗口里。
        if r_ok:
            self.wait_action(0.3)
            self._burst_heavy(1)
