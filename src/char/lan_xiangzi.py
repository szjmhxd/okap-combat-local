"""兰香子 · 5★ 冰/暗 · 爆发输出 / 调谐消耗 / 重击伤害（分类：增幅）。

分类列写的是「增幅」，但标签是纯输出向，所以按爆发位处理：E 召出木棺后
一次性把木棺升满、开 R 的全队增伤，再补一发重击就交场，木棺自己会在 18 秒里
持续打伤害。她的价值在木棺的持续时间，不在站场平 A。
"""

from src.char._roles import BurstChar


class LanXiangzi(BurstChar):
    display_name = "兰香子"

    # 星鸣技「幽寒柩」：24s 冷却，135% 冰伤、1 枚冰印记，木棺在场 18s。
    # 木棺升级：普攻第四段 / 星携技 / 星鸣技 +1 级，星决技 +2 级。
    SKILL_CD = {"e": 24.0}
    # 星协技「护影箓」：离场触发，81% 冰伤 + 冰冻 1s + 1 枚冰印记。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "out"
    # E 24s + 演出，留 2s 余量。
    RETURN_INTERVAL = 22.0

    # 重击是召唤魂影 + 魄影各打一段，没有蓄力段数，短按即可。
    HEAVY_DOWN_TIME = 0.8
    HEAVY_SETTLE = 0.3
    NO_ENEMY_ABORT = 1.0

    def do_perform(self) -> None:
        # E 先立木棺（1 级）；R 立刻 +2 级并挂全队伤害 +15%（24s），
        # 这样后面普攻第四段再 +1 级时，增伤已经从这一刻开始吃满 24 秒。
        e_ok = self.cast_skill("e", require_confirm=True, settle=0.4)
        r_ok = self.cast_skill("r")
        if r_ok:
            self.wait_action(0.35)
        # 普攻第四段给木棺 +1 级（第三型：木棺每 3 秒打 81% 暗 + 20% 冰）。
        self.normal_attack(4)
        heavy_ok = self.hold_attack(self.HEAVY_DOWN_TIME, settle=self.HEAVY_SETTLE,
                                    stop_without_enemy=self.NO_ENEMY_ABORT)
        q_ok = self.cast_skill("q")
        self.task.log_info(
            f"lanxiangzi burst: e={'sent' if e_ok else 'none'} r={'sent' if r_ok else 'none'} "
            f"heavy={'ok' if heavy_ok else 'none'} q={'sent' if q_ok else 'none'} "
            f"assist={'ready' if self.assist_ready(self.task.frame) else 'cd'} "
            f"next_e_in={self.skill_cd_remaining('e'):.1f}s")
