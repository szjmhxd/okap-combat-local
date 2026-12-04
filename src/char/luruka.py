"""璐璐卡 · 5★ 水/冰 · 敌方减益 / 己方增益 / 生存治疗（分类：赋予）。

三个标签全是辅助向，所以按「放完技能就撤」处理：E 挂「智慧之灵」（全队暴击率
+10%，24s）、R 召「勇气之灵」嘲讽 40s 并再给一层暴击率、离场再召「活力之灵」
持续治疗。重击两段蓄力能挂「流水之灵」减防 10%，属于敌方减益那一档，值得多花
1.4 秒补一次。
"""

from src.char._roles import SupportChar


class Luruka(SupportChar):
    display_name = "璐璐卡"

    # 星鸣技「洑流之源」：24s 冷却、可充能 2 次，「智慧之灵」10s，
    # 全队暴击率 +10%（24s）。
    SKILL_CD = {"e": 24.0}
    # 星协技「幽浪之声」：离场触发，「活力之灵」12s 每 2s 治疗全队 3%。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "out"
    RETURN_INTERVAL = 22.0
    # R「万灵的誓约」要消耗 1 枚水/冰印记才给全队暴击率 +10%。
    MARK_ELEMENTS = ("water", "ice")

    # 重击蓄力到二段才给「流水之灵」（敌方防御 -10%，24s）。
    HEAVY_CHARGE = 1.4
    HEAVY_SETTLE = 0.3
    # 减益收益低于站场时间，只有 E 真的放出来才补这一下。
    INCLUDE_HEAVY = True

    def after_cast_r(self, r_ok: bool) -> None:
        # 「勇气之灵」要 40s 才换一次，R 放完先让演出收尾再走位。
        if r_ok:
            self.wait_action(0.3)

    def finish_casts(self, e_ok: bool, r_ok: bool, q_ok: bool) -> None:
        # 重击挂减益放在 Q 之后：Q 只有 40% 星结合击，先把它打掉再花 1.4s 蓄力。
        if self.INCLUDE_HEAVY and e_ok:
            self.hold_attack(self.HEAVY_CHARGE, settle=self.HEAVY_SETTLE,
                             stop_without_enemy=1.0)
