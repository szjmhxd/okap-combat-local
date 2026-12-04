"""法兰塔 · 5★ 风/雷 · 持续输出 / 架势破坏 / 普攻伤害（分类：破坏）。

核心是「追击」：普攻或 E 之后在恰当时机按攻击键，最多连出 3 段追击，
第二/三段命中时消耗风/雷印记转超限伤害并对架势槽造成大量伤害。
E（18s）还给「烙印」——敌方架势被破坏时受到伤害 +15%。所以她是靠密接连点
把追击打满的站场输出，不设上场门控。
"""

from src.char._roles import FieldChar


class Faridah(FieldChar):
    display_name = "法兰塔"

    # 星鸣技「斩彻裂空」：18s 冷却，225% 风伤、2 枚风印记，命中后 2s 内连按必出追击。
    SKILL_CD = {"e": 18.0}
    # 星协技「追猎之翼」：入场触发，185% 风伤并直接起追击。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "in"

    # 追击没有读条提示，只能靠输入密度复刻「恰当时机」：周期 0.165s 的密连点。
    TAP_COUNT = 12
    NO_ENEMY_ABORT = 1.0

    def _chase(self, count: int = None) -> None:
        """追击靠密接连点触发，连三段打完为止。"""
        self.tap_attack(count or self.TAP_COUNT)

    def do_perform(self) -> None:
        # E 先开 2s 的「必出追击」窗口，再补 R 的架势破坏增伤，最后普攻续追击。
        e_ok = self.cast_skill("e", require_confirm=True, settle=0.35)
        if e_ok:
            self._chase()
        r_ok = self.cast_skill("r")
        self.normal_attack(4)
        self._chase(10)
        q_ok = self.cast_skill("q")
        self.task.log_info(
            f"faridah field: e={'sent' if e_ok else 'none'} r={'sent' if r_ok else 'none'} "
            f"q={'sent' if q_ok else 'none'} next_e_in={self.skill_cd_remaining('e'):.1f}s")
