"""夏儿 · 5★ 水/光 · 爆发输出 / 重击伤害（分类：爆发）。

伤害全在「满蓄力投枪」上：E（16s）和 R 各给 8 秒「勇毅」，勇毅期间满蓄重击
变成投枪（350% 光伤），若在技能后 8 秒内且有 2 枚水/光印记，投枪伤害再 +300%。
所以她的节奏是「技能 → 投枪 → 技能 → 投枪」，技能放完必须立刻接蓄力。
"""

from src.char._roles import BurstChar


class Shalle(BurstChar):
    display_name = "夏儿"

    # 星鸣技「旋光」：16s 冷却，460% 光伤并把目标拉到近身，「勇毅」8s。
    SKILL_CD = {"e": 16.0}
    # 星协技「踏波」：入场触发，260% 光伤，可直接接普攻第五段。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "in"
    # E 16s 一转，留 4s 给这套约 10s 的连招。
    RETURN_INTERVAL = 14.0

    # 满蓄力投枪：按太短会变成普通突刺（50%），3.6s 是本地实测值。
    HEAVY_DOWN_TIME = 3.6
    HEAVY_SETTLE = 0.35
    # E 的施放确认早于演出结束，立刻长按会被演出吃掉。注释写 0.5s、
    # 实机反复调到 0.7s 才稳定出投枪，别再往下压。
    E_TO_HEAVY_DELAY = 0.7
    NO_ENEMY_ABORT = 1.0

    def _throw(self) -> bool:
        return self.hold_attack(self.HEAVY_DOWN_TIME, settle=self.HEAVY_SETTLE,
                                stop_without_enemy=self.NO_ENEMY_ABORT)

    def do_perform(self) -> None:
        # E 必须确认图标熄灭才认为放出来：切人动画会吃掉按键，
        # 误判一次就是一整套 3.6s 的空蓄力（实机出现过好几次）。
        if not self.cast_skill("e", require_confirm=True):
            self.task.log_info(
                f"shalle field: E not cast (cd {self.skill_cd_remaining('e'):.1f}s) -> r/q/attacks")
            self.cast_skill("r")
            self.cast_skill("q")
            self.tap_attack(8)
            return
        with self.combat.combo_lock():
            self.sleep(self.E_TO_HEAVY_DELAY)
            e_done = self.task.active_time()
            self.task.log_info(
                f"shalle combo: {e_done:.2f}s, start heavy {self.HEAVY_DOWN_TIME:.2f}s")
            if not self._throw():
                self.task.log_info("shalle combo: throw interrupted after E, drop r/q")
                return
            self.task.log_info("shalle combo: throw done -> cast r/q")
            r_ok = self.cast_skill("r")
            if r_ok:
                self.wait_action(0.4)
                self._throw()
            q_ok = self.cast_skill("q")
            # 普攻第六段再给一次「勇毅」，下一次进场可以直接投枪。
            self.tap_attack(8)
            self.task.log_info(
                f"shalle combo: r={'sent' if r_ok else 'none'} q={'sent' if q_ok else 'none'} "
                f"next_e_in={self.skill_cd_remaining('e'):.1f}s")
