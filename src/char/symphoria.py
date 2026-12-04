"""西芙莉雅 · 4★ 风/木 · 持续输出 / 普攻伤害（分类：猛攻）。

她的轴是「风语 → 风息」：普攻每次命中叠 1 层「风语」，叠满 10 层换「风息」
（超限伤害 +18%，15s）并给 1 枚风印记。重击叠「绽放」，4 层后命中额外打出
一次 80% 木伤范围伤害并可消耗风/木印记转超限。E 只 3 秒冷却（触发后续攻击后
变 18 秒），露米会跟着补 120% 风伤。所以她是靠普攻段数堆出来的站场输出。
"""

from src.char._roles import FieldChar


class Symphoria(FieldChar):
    display_name = "西芙莉雅"

    # 星鸣技「穿流之舞」：首次 3s 冷却；触发后续攻击后变 18s。
    # 内部冷却按 18s 记，避免 3s 就重复发键（发不出去）。
    SKILL_CD = {"e": 18.0}
    # 星协技「余音之痕」：入场触发，箭矢 15% 风伤 + 1 枚木印记。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "in"

    # 重击「疾风之箭·重击」没有蓄力段数，短按即可。
    HEAVY_DOWN_TIME = 0.6
    HEAVY_SETTLE = 0.25
    # 风语要 10 层才换风息，普攻三段一轮约 3 层，所以铺两轮再重击。
    NORMAL_ROUNDS = 2
    NO_ENEMY_ABORT = 1.0

    def _stack_and_heavy(self) -> None:
        """普攻叠「风语」，再用重击叠「绽放」并触发范围伤害。"""
        for _ in range(self.NORMAL_ROUNDS):
            self.normal_attack(3)
        self.hold_attack(self.HEAVY_DOWN_TIME, settle=self.HEAVY_SETTLE,
                         stop_without_enemy=self.NO_ENEMY_ABORT)

    def do_perform(self) -> None:
        # E 先打（露米补 120%，也顺手消耗木印记转超限），吃到后面的普攻窗口。
        e_ok = self.cast_skill("e", require_confirm=True, settle=0.3)
        self._stack_and_heavy()
        r_ok = self.cast_skill("r")
        self._stack_and_heavy()
        q_ok = self.cast_skill("q")
        self.task.log_info(
            f"symphoria field: e={'sent' if e_ok else 'none'} r={'sent' if r_ok else 'none'} "
            f"q={'sent' if q_ok else 'none'} next_e_in={self.skill_cd_remaining('e'):.1f}s")
