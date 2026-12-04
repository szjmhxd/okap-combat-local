"""卡塔露 · 4★ 地/火 · 生存防御 / 印记添加（分类：赋予）。

定位是「护盾 + 印记」：重击长按进入防御姿态（减伤 95%），松手反击时获得
自身防御力 200% 的护盾；E 在「有护盾」时才能消耗印记转成超限伤害并挂
敌方受伤 +10%；R 直接给 400% 防御力的护盾。离场再把 20% 防御力换成主控攻击力。
所以顺序必须是「先举盾 → 再放 E」，反过来 E 的超限就打不出来。
"""

from src.char._roles import SupportChar


class Katalua(SupportChar):
    display_name = "卡塔露"

    # 星鸣技「掩身冲锋」：24s 冷却，325% 防御力的地伤；有护盾时可消耗 1 枚火/地
    # 印记转超限伤害，并使敌方受到的伤害 +10%（24s）。
    SKILL_CD = {"e": 24.0}
    # 星协技「不屈者」：离场触发，有护盾时把 20% 防御力换成主控攻击力（24s）。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "out"
    RETURN_INTERVAL = 22.0

    # 防御姿态要「超过 3 秒或被命中 1 次」才触发反击；没有受击识别，按 3.2s 走。
    GUARD_HOLD = 3.2
    # 反击演出 + 护盾生成，留一点收招时间再放 E。
    GUARD_SETTLE = 0.5

    def do_perform(self) -> None:
        # 先举盾反击拿护盾，E 的超限和「敌方受伤 +10%」都以护盾为前提。
        guard_ok = self.hold_attack(self.GUARD_HOLD, settle=self.GUARD_SETTLE)
        e_ok = self.cast_skill("e", require_confirm=True, settle=0.45)
        r_ok = self.cast_skill("r")
        if r_ok:
            self.wait_action(0.35)
        q_ok = self.cast_skill("q")
        self.task.log_info(
            f"katalua support: guard={'ok' if guard_ok else 'none'} "
            f"e={'sent' if e_ok else 'none'} r={'sent' if r_ok else 'none'} "
            f"q={'sent' if q_ok else 'none'} "
            f"assist={'ready' if self.assist_ready(self.task.frame) else 'cd'} "
            f"next_e_in={self.skill_cd_remaining('e'):.1f}s")
        if not (e_ok or r_ok or q_ok):
            self.wait_action(0.35)
