"""枫糖 · 4★ 光/木 · 己方增益 / 普攻伤害（分类：增幅）。

第一标签是己方增益，所以按辅助位处理：E 给全队攻击 +5%（24s）+ 1 枚光印记，
在「喵喵连击」期间还能打第二段（245% 多段光伤 + 全队伤害 +5%，24s）；R 的法阵
持续 10s、法阵内主控超限强度 +6%，开完就该切走让主 C 吃满这 10 秒。

第二标签「普攻伤害」体现在收尾：连击期间每次命中额外造成 2% 攻击力的真实伤害，
所以放完技能补几段平 A 比立刻下场划算。
"""

from src.char._roles import SupportChar


class Maple(SupportChar):
    display_name = "枫糖"

    # 星鸣技「闪亮旋风」：24s 冷却，全队攻击 +5%（24s）、1 枚光印记；
    # 连击期间可再打一段 245% 光伤 + 全队伤害 +5%（24s）。
    SKILL_CD = {"e": 24.0}
    # 星协技「元气鼓舞」：离场触发，50% 光伤 + 1 枚光印记。
    ASSIST_CD = 24.0
    ASSIST_TRIGGER = "out"
    # E 与离场协技都是 24s，最短间隔取 18s：太短上来只能空 A。
    RETURN_INTERVAL = 18.0

    # 重击「星喵舞步·重击」没有蓄力段数，按短重击处理。
    # 实机如果点不出「喵喵连击」，先把这个值往上加。
    HEAVY_DOWN_TIME = 0.5
    HEAVY_SETTLE_TIME = 0.25
    # 「喵喵连击」持续 10s，HUD 上没有可读标识，只能按施放时刻自算窗口。
    COMBO_DURATION = 10.0
    # 第二段 E：第一段的图标熄灭早于演出结束，留一点收招再按。
    SECOND_CAST_DELAY = 0.45
    # 收尾平 A 段数：连击期间每击额外 2% 真实伤害，四段普攻最划算。
    FINISH_TAPS = 6
    NO_ENEMY_ABORT = 1.0

    _combo_until = -1.0

    def _combo_active(self) -> bool:
        return self.task.active_time() < self._combo_until

    def _open_combo(self) -> bool:
        """重击拿「喵喵连击」。窗口还没过期就不重复重击。"""
        if self._combo_active():
            return True
        if not self.hold_attack(self.HEAVY_DOWN_TIME, settle=self.HEAVY_SETTLE_TIME,
                                stop_without_enemy=self.NO_ENEMY_ABORT):
            self.task.log_info("maple: heavy interrupted -> combo not opened")
            return False
        self._combo_until = self.task.active_time() + self.COMBO_DURATION
        self.task.log_info(f"maple: heavy ok -> combo for {self.COMBO_DURATION:.0f}s")
        return True

    def _cast_second_e(self) -> bool:
        """星鸣技第二段：连击期间施放过 E 后 10s 内再按一次。

        第二段的图标不是「充能就绪」，``skill_ready("e")`` 读不出来，而且第一段
        刚 mark 过 24s 内部冷却，走 ``cast_skill`` 会被 CD 门挡掉。这里只确认自己
        还在场就盲发一次，成败交给实机日志。
        """
        if not self._combo_active() or not self.wait_action():
            return False
        if self.SECOND_CAST_DELAY:
            self.sleep(self.SECOND_CAST_DELAY)
        if self.task.send_key("e") is False:
            self.task.log_info("maple: second E not sent")
            return False
        self.mark_skill_used("e")
        self.task.log_info("maple: second E sent")
        return True

    def do_perform(self) -> None:
        # 顺序：重击开连击 → E 一段 → E 二段 → R 法阵 → Q → 平 A 收尾。
        # R 放最后是有意的：法阵 10s、主控超限强度 +6%，开完立刻切走，
        # 这 10s 正好整段落在主 C 的站场时间里。
        combo = self._open_combo()
        e_ok = False
        second_ok = False
        if combo:
            e_ok = self.cast_skill("e", require_confirm=True, settle=self.SECOND_CAST_DELAY)
            if e_ok:
                second_ok = self._cast_second_e()
        r_ok = self.cast_skill("r")
        q_ok = self.cast_skill("q")
        if combo or r_ok or q_ok:
            self.tap_attack(self.FINISH_TAPS)
        self.task.log_info(
            f"maple perform: combo={'on' if self._combo_active() else 'off'} "
            f"e={'sent' if e_ok else 'none'} e2={'sent' if second_ok else 'none'} "
            f"r={'sent' if r_ok else 'none'} q={'sent' if q_ok else 'none'} "
            f"next_e_in={self.skill_cd_remaining('e'):.1f}s "
            f"assist={'ready' if self.assist_ready(self.task.frame) else 'cd'}")
