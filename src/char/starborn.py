"""星临者 · 4★ 无 · 己方增益 / 印记添加（分类：增幅）。

她的两个标签都是辅助向，核心价值是 E 的「辉映」（全队防御穿透 +10%，24s）、
星赐的「敌方受到全属性伤害 +10%」（24s）以及「再获得 1 枚全队上次的印记」——
都是给队伍铺路的，自己不需要站场。所以按「放完技能就撤」处理。

「无属性」只影响伤害类型，不影响出手顺序：E → R → Q。
"""

from src.char._roles import SupportChar


class Starborn(SupportChar):
    display_name = "星临者"

    # 星鸣技「明耀之光」：24s 冷却，135% 无属性伤害，「辉映」24s，
    # 第一击命中后再拿 1 枚全队上次获得的印记。
    SKILL_CD = {"e": 24.0}
    # 星协技「星辉之环」：离场触发，再拿 1 枚印记 + 友方全体攻击力 +5%（24s）。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "out"
    RETURN_INTERVAL = 23.0
    # R「终将归于星海」不消耗印记，只额外产印记，所以不设印记门槛。

    def finish_casts(self, e_ok: bool, r_ok: bool, q_ok: bool) -> None:
        # 星赐的易伤挂在 E 的命中上，E 放出来后补两下确保第一击真的落实。
        if e_ok:
            self.tap_attack(2)
