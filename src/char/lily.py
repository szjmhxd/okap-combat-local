"""莉莉 · 4★ 风 · 生存防御 / 印记添加（分类：增幅）。

定位是「护盾 + 印记」，不是输出：E 给全队风伤 +20%（24s）和「意志」，离场还带
一层全队减伤 19% 的「守护」。所以整套逻辑就是「转好才上来，放完就走」。
"""

from src.char._roles import SupportChar


class Lily(SupportChar):
    display_name = "莉莉"

    # 星鸣技「不屈之心」：18s 冷却，200% 风伤、1 枚风印记、「意志」24s、
    # 全队风属性伤害 +20%（24s）。
    SKILL_CD = {"e": 18.0}
    # 星协技「骑士加护」：离场触发，全队「守护」减伤 19%，持续 6s。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "out"
    # E 的 18s 冷却 + 演出，留 2s 余量。
    RETURN_INTERVAL = 20.0
    # R「绝境高墙」是「至多获得 3 枚风印记」，不消耗印记，所以不设印记门槛。

    def finish_casts(self, e_ok: bool, r_ok: bool, q_ok: bool) -> None:
        # 她的伤害占比很低，但「意志」期间被击中能自动精准防御并产 2 枚风印记，
        # 所以放完技能补两下平 A 让怪有机会打她，比立刻下场更划算。
        if e_ok or r_ok:
            self.tap_attack(3)
