"""洛卿 · 5★ 水 · 持续输出 / 调谐消耗（分类：赋予）。

分类列写「赋予」，但两个标签都是输出向，所以按站场处理。她的机制是
「印记 → 消耗」：E 第一段给自己「溯洄」（12s），溯洄期间普攻总共会附加至多
3 枚水属性失序印记；E 第二段召出玉环自动攻击 5 秒，并让主控攻击力 +30%；
R 除了 2205% 的单发，还会铺一层雨帘结界（5.6s、每秒 210%）再补 3 枚印记。
重击命中额外给 8 点星决蓄能，所以 R 之前尽量插一发重击。

注：本地客户端还没有这个角色的文件，类名按官方命名习惯取 ``Luoqing``，
在「角色管理」里截图绑定即可。
"""

from src.char._roles import FieldChar


class Luoqing(FieldChar):
    display_name = "洛卿"

    # 星鸣技「沧龙洄」：24s 冷却，两段。第一段 680% + 「溯洄」12s，
    # 第二段 420% + 召出玉环自动攻击 5s（至多 231%）。
    SKILL_CD = {"e": 24.0}
    # 星协技「翔龙影」：离场触发，雷雨 5.6s、每秒 38%，并额外附加至多 3 枚印记。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "out"

    # 第二段 E：第一段的图标熄灭早于演出结束，留一点收招再按。
    SECOND_CAST_DELAY = 0.5
    # 「溯洄」12s，普攻在这段窗口里才附加失序印记。
    RETRO_DURATION = 12.0
    # 重击没有蓄力段数，短按即可（361% + 8 点星决蓄能）。
    HEAVY_DOWN_TIME = 0.5
    HEAVY_SETTLE = 0.25
    NO_ENEMY_ABORT = 1.0

    _retro_until = -1.0

    def _retro_active(self) -> bool:
        return self.task.active_time() < self._retro_until

    def _cast_second_e(self) -> bool:
        """星鸣技第二段：第一段放完后再按一次，盲发。

        第二段不是「充能就绪」状态，``skill_ready("e")`` 读不出来，而且第一段
        刚 mark 过 24s 内部冷却，走 ``cast_skill`` 会被 CD 门挡掉。
        """
        if not self.wait_action():
            return False
        self.sleep(self.SECOND_CAST_DELAY)
        if self.task.send_key("e") is False:
            self.task.log_info("luoqing: second E not sent")
            return False
        self.mark_skill_used("e")
        self.task.log_info("luoqing: second E sent (ring + main-char atk +30%)")
        return True

    def do_perform(self) -> None:
        # E 两段（溯洄 + 玉环）→ 普攻把 3 枚失序印记铺满 → 重击补蓄能 → R → 再普攻。
        e_ok = self.cast_skill("e", require_confirm=True, settle=self.SECOND_CAST_DELAY)
        if e_ok:
            self._retro_until = self.task.active_time() + self.RETRO_DURATION
            self._cast_second_e()
        self.normal_attack(4)
        self.hold_attack(self.HEAVY_DOWN_TIME, settle=self.HEAVY_SETTLE,
                         stop_without_enemy=self.NO_ENEMY_ABORT)
        r_ok = self.cast_skill("r")
        if r_ok:
            self.wait_action(0.35)
        # 雨帘结界 5.6s 内继续普攻，把结界附带的印记一起收进超限。
        self.normal_attack(4)
        q_ok = self.cast_skill("q")
        self.task.log_info(
            f"luoqing field: e={'sent' if e_ok else 'none'} retro={'on' if self._retro_active() else 'off'} "
            f"r={'sent' if r_ok else 'none'} q={'sent' if q_ok else 'none'} "
            f"next_e_in={self.skill_cd_remaining('e'):.1f}s")
