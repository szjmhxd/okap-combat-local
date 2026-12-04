"""源千代 · 5★ 暗 · 战斗定位标签页为空（分类：爆发）。

wiki 上这个角色的「战斗定位」标签框没填，只能按分类列的「爆发」处理：
E 10s 一转、R 是高倍率单发，伤害集中在满蓄重击（966%）和 R（2100%）上，
所以做成「技能好了才上来打一套」的爆发位，不长期占场。

循环核心是「鬼火」：普攻第四段和满蓄重击各叠 1 层（至多 3 层），E 每消耗 1 层
打 2 次追击，所以必须先叠再放 E，顺序不能反。
"""

from src.char._roles import BurstChar


class MinamotoChiyo(BurstChar):
    display_name = "源千代"

    # 星鸣技「势中刀·百斩一瞬」：10s 冷却，420% 暗伤；消耗「鬼火」额外攻击，
    # 每层 2 次、每次 42%；再消耗 1 枚水/冰/暗失序印记使伤害提升 485%。
    SKILL_CD = {"e": 10.0}
    # 星协技「流刀·化影」：入场触发，420% 暗伤 + 1 层鬼火，并从普攻第三段末段起手。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "in"
    # E 只有 10s，出场间隔压到 10s 出头即可（连招本身约 6s）。
    RETURN_INTERVAL = 9.0

    # 满蓄重击 9 段共 966%，提前松手只有 3 段 284% —— 宁可多按 0.2s。
    FULL_CHARGE = 2.2
    # 普攻第五段 / 星鸣技 / 星决技之后蓄力时间缩短，第二发用更短的时长。
    SHORT_CHARGE = 1.5
    HEAVY_SETTLE = 0.3
    NO_ENEMY_ABORT = 1.0

    def _charged_heavy(self, duration: float) -> bool:
        return self.hold_attack(duration, settle=self.HEAVY_SETTLE,
                                stop_without_enemy=self.NO_ENEMY_ABORT)

    def do_perform(self) -> None:
        # 先叠鬼火（普攻第四段 + 满蓄重击各 1 层），再让 E 吃掉，最后 R 打单发。
        self.normal_attack(5)
        heavy_ok = self._charged_heavy(self.FULL_CHARGE)
        e_ok = self.cast_skill("e", require_confirm=True, settle=0.35)
        r_ok = self.cast_skill("r")
        if r_ok:
            self.wait_action(0.4)
        # E/R 都已缩短蓄力时间，第二发用短蓄力。
        self._charged_heavy(self.SHORT_CHARGE)
        q_ok = self.cast_skill("q")
        self.task.log_info(
            f"chiyo burst: heavy={'ok' if heavy_ok else 'none'} "
            f"e={'sent' if e_ok else 'none'} r={'sent' if r_ok else 'none'} "
            f"q={'sent' if q_ok else 'none'} next_e_in={self.skill_cd_remaining('e'):.1f}s")
