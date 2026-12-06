from __future__ import annotations

import time
from enum import Enum, IntEnum
from math import isfinite
from typing import TYPE_CHECKING

from ok import Logger

from src.char import BASE_CHAR_NAME
from src.image.combat_hud import assist_ready as assist_hud_ready
from src.image.combat_hud import skill_ready

if TYPE_CHECKING:
    from src.combat.combat import Combat
    from src.combat.combat_state import CombatState
    from src.core.base_game_task import BaseGameTask


class SwitchPriority(IntEnum):
    """默认调度器的切人优先级，可用 HIGH + 1 等数值细调。"""

    NO = 0
    LOW = 100
    NORMAL = 200
    HIGH = 300
    MUST = 400


class SkillCastResult(Enum):
    NOT_SENT = "not_sent"
    SENT = "sent"
    CONFIRMED = "confirmed"

    @property
    def sent(self) -> bool:
        return self is not SkillCastResult.NOT_SENT

    def __bool__(self) -> bool:
        return self.sent


class BaseChar:
    """角色的身份和专属动作。战斗信息从所属 Combat 的共享状态读取。"""

    display_name = "默认"
    defer_opening = False
    # 技能说明冷却（秒），键为 r/e/q。R 是能量技，只受充能限制，这里不填。
    SKILL_CD: dict[str, float] = {}
    # 施放本身占用时间（演出 + 输入），实测按 0.5s 计，和说明冷却一起算成内部冷却。
    CD_MARGIN = 0.5
    # 星协技：切换角色时自动触发，同样有独立冷却。
    ASSIST_CD = 0.0
    # "in" = 切入时触发；"out" = 切出时触发。
    ASSIST_TRIGGER = ""
    ATTACK_DOWN_TIME = 0.045
    ATTACK_INTERVAL = 0.28
    # 人手平 A 的实测节奏（2026-12-02 输入日志）：每次按下 0.082s，
    # 相邻两次按下间隔 0.165s。click 本身阻塞 down_time，所以等待取 0.165-0.082。
    TAP_DOWN_TIME = 0.082
    TAP_INTERVAL = 0.083
    TAP_COUNT = 8
    # 反击（完美闪避后的极限反击 / 精准防御后的反击）按同一份手测节奏连点：
    # 周期 0.165s、每次按住 0.082s，共 11 次。各角色能打出的段数不同，后续实测再覆盖。
    COUNTER_TAP_COUNT = 11
    # require_confirm 模式下：隔多久重按一次，以及最多等多久确认。
    SKILL_RETRY_INTERVAL = 0.25
    SKILL_CONFIRM_WINDOW = 1.2
    # 闪避（Shift）、防御（鼠标右键）都是点按，不按住。
    DODGE_DOWN_TIME = 0.08
    BLOCK_DOWN_TIME = 0.08
    # 官方教学：红闪 → 闪避 → 反击；黄闪 → 防御 → 反击。手测两个提示窗口都很宽裕，
    # 可以「先闪避、再格挡、最后平 A 反击」，所以两段之间只留演出收招的时间。
    DODGE_TO_BLOCK_DELAY = 0.25
    BLOCK_TO_COUNTER_DELAY = 0.25
    # 反击（完美闪避后的极限反击 / 精准防御后的反击）按同一份手测节奏连点：
    # 周期 0.165s、每次按住 0.082s，共 11 次。各角色能打出的段数不同，后续实测再覆盖。
    COUNTER_TAP_COUNT = 11
    # 闪避（Shift）、防御（鼠标右键）都是点按，不按住。
    DODGE_DOWN_TIME = 0.08
    BLOCK_DOWN_TIME = 0.08
    # 官方教学：红闪 → 闪避 → 反击；黄闪 → 防御 → 反击。手测两个提示窗口都很宽裕，
    # 可以「先闪避、再格挡、最后平 A 反击」，所以两段之间只留演出收招的时间。
    DODGE_TO_BLOCK_DELAY = 0.25
    BLOCK_TO_COUNTER_DELAY = 0.25
    # 蓄力期间检测敌方血条的最小间隔，避免每帧跑形态学。
    ENEMY_CHECK_INTERVAL = 0.4

    def __init__(
        self,
        combat: Combat,
        index: int,
        char_name: str | None = None,
        confidence: float = 1.0,
    ) -> None:
        self.combat = combat
        self.index = index
        self.char_name = char_name or self.__class__.__name__
        self.confidence = float(confidence)
        self.logger = Logger.get_logger(self.name)

    @property
    def task(self) -> BaseGameTask:
        return self.combat.task

    @property
    def state(self) -> CombatState:
        return self.combat.state

    @property
    def is_current_char(self) -> bool:
        return self.combat.get_current_char() is self

    @property
    def last_switch_time(self) -> float:
        return self.combat.slot_state(self).last_switch_time

    @property
    def last_switch_in_time(self) -> float:
        return self.combat.slot_state(self).last_switch_in_time

    @property
    def last_perform(self) -> float:
        return self.combat.slot_state(self).last_perform

    @property
    def last_perform_end(self) -> float:
        return self.combat.slot_state(self).last_perform_end

    @property
    def name(self) -> str:
        return self.__class__.__name__

    @property
    def is_unknown(self) -> bool:
        """槽位头像没绑到任何专属角色。

        这种站位没有任何技能数据（``SKILL_CD`` 为空、专属打法是基类的三连），
        读技能图标也只是空转，所以只能平 A 撑场，并且不该被调度器当成切人目标。
        """
        return self.char_name == BASE_CHAR_NAME

    def __repr__(self) -> str:
        return self.name

    def __str__(self) -> str:
        return self.name

    def __eq__(self, other: object) -> bool:
        if isinstance(other, BaseChar):
            return self.char_name == other.char_name and self.name == other.name and self.index == other.index
        return False

    def perform(self) -> None:
        """记录行动起点，仍在场且完整执行专属动作时再记录终点。"""
        self.combat.record_perform(self)
        self.do_perform()
        if self.state.active and self.is_current_char:
            self.combat.slot_state(self).last_perform_end = self.task.active_time()
        self.logger.debug(f"perform finished char={self.name} index={self.index}")

    def do_perform(self) -> None:
        """用完本轮可用的技能后交回调度器。"""
        if self.is_unknown:
            # 未绑定角色的技能图标读不准，cast_rotation 只会空转；至少把平 A 打出去，
            # 别让整队站着等调度器反复切人（实测会退化成两人无限互切）。
            self.tap_attack()
            return
        self.cast_rotation()

    def action_frames(self, time_out: float, *, require_hud: bool = True):
        """交付出可输入的帧。手动换人或脱战即可中断动作。

        ``require_hud=True`` 只把「HUD 确认当前角色」的帧交给调用方——读技能图标
        必须如此，否则无法判断按键有没有生效。

        ``require_hud=False`` 允许在 HUD 不可见（首领演出、星决技、破盾硬直把队伍栏
        整个遮掉）时继续交付。平 A/蓄力这类动作不看图标，之前它们在这类窗口里会
        一直等不到帧，表现为角色站在原地看着，什么都不做。观测到换成别的角色时
        仍然立即停止，避免对着已经下场的角色发输入。
        """
        for frame in self.task.loop(time_out=time_out, raise_if_time_out=False):
            self.check_combat()
            observed = self.combat.update_state(frame)
            if not self.is_current_char or not self.state.active:
                return
            # 破盾提示与当前角色识别无关，即便 HUD 暂时抖动也要抢占按 F。
            if self.combat.handle_frame_action():
                self.sleep(0.06)
                continue
            if observed is self or (observed is None and not require_hud):
                yield frame
            self.sleep(0.06)

    def wait_action(self, duration: float = 0.0) -> bool:
        """等到时长已过且仍可输入的第一帧。零时长也会确认出战角色。"""
        if duration < 0 or not isfinite(duration):
            raise ValueError("duration must be finite and nonnegative")
        until = self.task.active_time() + duration
        for _ in self.action_frames(duration + 1.0, require_hud=False):
            if self.task.active_time() >= until:
                return True
        return False

    def skill_ready(self, key: str, *, frame=None) -> bool:
        """查询 R/E/Q 的图标状态。传入现有画面时只读取该帧，不会推进全队的识别状态。"""
        if key not in ("r", "e", "q"):
            raise ValueError(f"Unknown skill: {key}")
        if frame is not None:
            visible, index, count = self.combat.team_manager.team_state(frame)
            return (self.state.active and visible and 0 <= index < count == len(self.combat.chars)
                    and index == self.index and self.combat.chars[index] is self and skill_ready(frame, key))
        for frame in self.action_frames(1.0):
            return skill_ready(frame, key)
        return False

    def skill_cd_remaining(self, key: str) -> float:
        """内部冷却还剩多少秒。没填说明冷却的技能（R/Q）恒为 0。"""
        until = self.combat.slot_state(self).skill_cd_until.get(key)
        if until is None:
            return 0.0
        return max(0.0, until - self.task.active_time())

    def skill_off_cooldown(self, key: str) -> bool:
        """只按内部时钟判断冷却，不读画面，供调度器挑选上场时机。"""
        return self.skill_cd_remaining(key) <= 0.0

    def mark_skill_used(self, key: str) -> None:
        """记录施放时刻：说明冷却 + 施放占用，作为下一次可用时间。"""
        cooldown = self.SKILL_CD.get(key, 0.0)
        if cooldown <= 0:
            return
        until = self.task.active_time() + cooldown + self.CD_MARGIN
        self.combat.slot_state(self).skill_cd_until[key] = until
        self.task.log_info(
            f"skill cd: char={self.name} key={key} base={cooldown:.1f}s "
            f"margin={self.CD_MARGIN:.1f}s -> ready in {cooldown + self.CD_MARGIN:.1f}s")

    def assist_cd_remaining(self) -> float:
        """星协技剩余冷却。切入型从最后一次切入算，切出型从最后一次切出算。"""
        if self.ASSIST_CD <= 0:
            return 0.0
        if self.ASSIST_TRIGGER == "out":
            base = self.last_switch_time
        else:
            base = self.last_switch_in_time
        if base < 0:
            return 0.0
        return max(0.0, base + self.ASSIST_CD + self.CD_MARGIN - self.task.active_time())

    def assist_ready(self, frame=None) -> bool:
        """这次上场/下场时星协技会不会触发。

        星协技就绪时数字徽标外圈会亮成星环，这是权威信号；脱战、复活或跨战斗后
        内部计时可能不准，所以画面读到就绪就直接采信，读不到再用计时兜底。
        """
        if self.ASSIST_CD <= 0:
            return False
        if frame is not None and assist_hud_ready(frame, self.index):
            return True
        return self.assist_cd_remaining() <= 0.0

    def cast_skill_once(self, key: str, *, settle: float = 0.35) -> SkillCastResult:
        """最多发一次键。剩余充能使图标持续就绪时，只报告已发键。"""
        if key not in ("r", "e", "q") or not isfinite(settle) or settle < 0:
            raise ValueError("Expected r/e/q and a finite nonnegative settle time")
        # 内部冷却未到就不再发键，避免图标抖动导致同一技能连放。
        if not self.skill_off_cooldown(key):
            return SkillCastResult.NOT_SENT
        for frame in self.action_frames(1.0):
            if not self.skill_ready(key, frame=frame) or self.task.send_key(key) is False:
                return SkillCastResult.NOT_SENT
            self.mark_skill_used(key)
            break
        else:
            return SkillCastResult.NOT_SENT
        until = self.task.active_time() + settle
        result = SkillCastResult.SENT
        for frame in self.action_frames(settle + 1.0):
            if not self.skill_ready(key, frame=frame):
                result = SkillCastResult.CONFIRMED
            if self.task.active_time() >= until:
                break
        return result

    def cast_skill(self, key: str, *, require_confirm: bool = False, settle: float = 0.0) -> bool:
        """在前一段演出结束后施放，返回是否真的放出去了。

        默认模式发出一次键就返回 True：图标的熄灭交给后续动作自然观察，R/Q 这类
        充能技在剩余能量下图标可能一直是亮的，等确认会连发。

        ``require_confirm=True`` 改成「看到图标熄灭才算成功」：按键被切人/演出动画
        吃掉时按 ``SKILL_RETRY_INTERVAL`` 重按，``SKILL_CONFIRM_WINDOW`` 内仍没
        确认就返回 False。夏儿的 E 决定后面接不接蓄力，必须用这个模式——原来按完
        下一帧就报成功，E 被吃掉时照样进蓄力分支，实机出现过好几次空蓄力 3.6s。

        ``settle`` 是「确认放出后再等多久」：图标熄灭只代表技能进冷却，演出还没走完，
        这段时间里发下一个键会被吃掉（艾妮丝的 E→R 就是这个问题）。
        """
        if not self.skill_off_cooldown(key):
            return False
        if not require_confirm:
            for frame in self.action_frames(5.0):
                if not self.skill_ready(key, frame=frame):
                    return False
                if self.task.send_key(key) is False:
                    return False
                self.mark_skill_used(key)
                if settle:
                    self.wait_action(settle)
                return True
            return False
        # 确认模式：只有在画面里看到图标熄灭（= 技能进冷却）才算放出。
        pressed = False
        last_press = 0.0
        for frame in self.action_frames(self.SKILL_CONFIRM_WINDOW):
            if not self.skill_ready(key, frame=frame):
                if pressed and settle:
                    self.wait_action(settle)
                return pressed
            now = self.task.active_time()
            if not pressed or now - last_press >= self.SKILL_RETRY_INTERVAL:
                if self.task.send_key(key) is False:
                    return False
                self.mark_skill_used(key)
                pressed = True
                last_press = now
        return False

    def cast_rotation(self) -> bool:
        burst_cast = self.cast_skill("r")
        self.cast_skill("e")
        self.cast_skill("q")
        return burst_cast

    def normal_attack(self, count: int = 1, *, interval: float | None = None,
                      down_time: float | None = None, allow_dodge: bool = True) -> bool:
        """按角色的攻击间隔发出指定段数，并等完末段的衔接窗口。

        ``allow_dodge`` 在开打前先看一次红闪：闪避的优先级只高于平 A，所以平 A
        才是它唯一的插入点——连招和技能进行中不会被闪避打断。
        """
        interval = self.ATTACK_INTERVAL if interval is None else interval
        down_time = self.ATTACK_DOWN_TIME if down_time is None else down_time
        if not isinstance(count, int) or count < 0 or any(t < 0 or not isfinite(t) for t in (interval, down_time)):
            raise ValueError("Expected a nonnegative attack count and finite nonnegative timings")
        if not count:
            return True
        if allow_dodge:
            self.combat.try_dodge()

        next_attack = self.task.active_time()
        for _ in self.action_frames(count * (interval + down_time) + 2.0, require_hud=False):
            if self.task.active_time() < next_attack:
                continue
            # 每一拍都看一眼闪避：只在起手看一次的话，1.5~2s 的连点期间来红闪只能硬吃。
            if allow_dodge and self.combat.try_dodge():
                next_attack = self.task.active_time() + interval
                continue
            if self.task.click(down_time=down_time) is False:
                return False
            count -= 1
            if not count:
                # 最后一拍之后到 wait_action 之间不再进循环，红闪若正好落在这 0.2s
                # 里就没机会插进去了（实机 04:48:43 漏过一次），收尾再试一次。
                if allow_dodge:
                    self.combat.try_dodge()
                return not interval or self.wait_action(interval)
            next_attack = self.task.active_time() + interval
        return False

    def tap_attack(self, count: int | None = None) -> bool:
        """按实测的人手节奏连点，复刻玩家的平 A 输入密度。

        实测 12 次点击跨约 1.8s（周期 0.165s、每次按住 0.082s）。游戏未必每一下都
        判定成攻击，所以复刻的是「输入节奏 + 次数」，不按游戏内实际命中次数推算。
        """
        count = self.TAP_COUNT if count is None else count
        start = self.task.active_time()
        done = self.normal_attack(count, interval=self.TAP_INTERVAL, down_time=self.TAP_DOWN_TIME)
        elapsed = self.task.active_time() - start
        self.task.log_info(
            f"tap_attack: char={self.name} count={count} interval={self.TAP_INTERVAL:.3f}s "
            f"down={self.TAP_DOWN_TIME:.3f}s -> {'done' if done else 'interrupted'} {elapsed:.2f}s")
        return done

    def hold_attack(self, duration: float, *, settle: float = 0.0,
                    stop_without_enemy: float = 0.0) -> bool:
        """保持左键，失去当前角色、破盾抢占或任务中断时在原来的输入设备上松开。

        ``stop_without_enemy`` 大于 0 时，长按期间连续这么多秒看不到敌方血条就提前
        松手（目标已被清掉，蓄力没有意义）。检测每 0.4 秒做一次，避免每帧跑形态学。
        """
        if any(t < 0 or not isfinite(t) for t in (duration, settle, stop_without_enemy)):
            raise ValueError("Hold and settle times must be finite and nonnegative")
        # 重击属于连招的一部分，优先级高于闪避，所以这里不检查红闪；只在下手前
        # 确认当前角色还能输入（闪避/格挡会在此前的 action_frames 里抢占）。
        if not self.wait_action():
            self.task.log_info(f"hold_attack skip: char={self.name} not actionable before mouse_down")
            return False
        interaction = self.task.executor.interaction
        start = self.task.active_time()
        started = time.monotonic()
        # 默认认为按满 duration 自然结束，提前退出时改写原因，便于区分「被打断」和「时间到了」。
        reason = "duration elapsed"
        interrupted = False
        no_enemy_since: float | None = None
        next_enemy_check = start
        try:
            interaction.mouse_down(key="left")
            self.task.log_info(
                f"hold_attack down: char={self.name} duration={duration:.2f}s settle={settle:.2f}s"
                + (f" stop_without_enemy={stop_without_enemy:.2f}s" if stop_without_enemy else ""))
            for frame in self.task.loop(time_out=duration, raise_if_time_out=False):
                self.check_combat()
                observed = self.combat.update_state(frame)
                # HUD 抖动时 update_state 返回 None，不能因此松开重击；只有真的换人才停。
                if self.task.executor.interaction is not interaction:
                    reason = "interaction replaced"
                elif not self.state.active:
                    reason = "combat inactive"
                elif observed is not None and observed is not self:
                    reason = f"switched to {observed.name}"
                elif self.combat.handle_frame_action():
                    reason = "frame action (block/break)"
                elif stop_without_enemy > 0:
                    now = self.task.active_time()
                    if now >= next_enemy_check:
                        next_enemy_check = now + self.ENEMY_CHECK_INTERVAL
                        if self.combat.enemy_visible(frame):
                            no_enemy_since = None
                        elif no_enemy_since is None:
                            no_enemy_since = now
                        elif now - no_enemy_since >= stop_without_enemy:
                            reason = f"no enemy for {now - no_enemy_since:.1f}s"
                            interrupted = True
                            break
                    continue
                else:
                    continue
                interrupted = True
                break
        finally:
            try:
                interaction.mouse_up(key="left")
            finally:
                held = self.task.active_time() - start
                self.task.log_info(
                    f"hold_attack up: char={self.name} reason={reason} "
                    f"held={held:.2f}s real={time.monotonic() - started:.2f}s target={duration:.2f}s")
        if interrupted:
            return False
        if not settle:
            return True
        settled = self.wait_action(settle)
        self.task.log_info(
            f"hold_attack settle: char={self.name} {settle:.2f}s -> {settled} "
            f"total={self.task.active_time() - start:.2f}s")
        return settled

    def dodge(self) -> bool:
        return self.wait_action() and self.press_dodge()

    def jump(self) -> bool:
        return self.wait_action() and self.task.send_key("space", down_time=0.08) is not False

    def block(self) -> bool:
        return self.wait_action() and self.press_block()

    def press_dodge(self) -> bool:
        """不看 HUD 直接点按 Shift。

        强力攻击常带演出，演出期间队伍栏隐藏，``update_state`` 返回 None，
        ``wait_action`` 会一直等不到确认帧——等到的这一秒正好把闪避窗口错过。
        反应类动作用盲发，只靠调用方保证在战斗中。
        """
        return self.task.send_key("lshift", down_time=self.DODGE_DOWN_TIME) is not False

    def press_block(self) -> bool:
        """不看 HUD 直接点按鼠标右键（防御），理由同 ``press_dodge``。"""
        return self.task.click(key="right", down_time=self.BLOCK_DOWN_TIME) is not False

    def counter_attack(self, count: int | None = None, *, blind: bool = False) -> bool:
        """反击的平 A 连点，节奏与普通平 A 相同，段数按反击窗口统一为 11 次。

        ``blind`` 用固定时间推进而不等确认帧：反击窗口紧跟在格挡演出后面，
        演出期间 HUD 同样可能不可见，等帧会把前几段吃掉。
        """
        count = self.COUNTER_TAP_COUNT if count is None else count
        start = self.task.active_time()
        if blind:
            done = True
            for index in range(count):
                if self.task.click(down_time=self.TAP_DOWN_TIME) is False:
                    done = False
                    break
                if index + 1 < count:
                    self.sleep(self.TAP_INTERVAL)
        else:
            done = self.normal_attack(count, interval=self.TAP_INTERVAL, down_time=self.TAP_DOWN_TIME)
        self.task.log_info(
            f"counter_attack: char={self.name} count={count} interval={self.TAP_INTERVAL:.3f}s "
            f"down={self.TAP_DOWN_TIME:.3f}s blind={blind} -> {'done' if done else 'interrupted'} "
            f"{self.task.active_time() - start:.2f}s")
        return done

    def block_counter(self, count: int | None = None) -> bool:
        """只格挡 → 平 A 连点反击，不带闪避。

        黄闪走 ``guard_counter``（先闪避再格挡），这个方法保留给不需要闪避的
        收招/补刀场合。整条链**不看 HUD**：格挡按固定时长衔接，反击按固定节奏
        连点，否则演出隐藏队伍栏时会卡在等确认帧上错过窗口。整套期间锁住切人。
        """
        if not self.combat.state.active:
            return False
        start = self.task.active_time()
        with self.combat.combo_lock():
            if not self.press_block():
                self.task.log_info(f"block_counter: char={self.name} block not sent")
                return False
            self.task.log_info(
                f"block_counter: char={self.name} block at {self.task.active_time() - start:.2f}s")
            self.sleep(self.BLOCK_TO_COUNTER_DELAY)
            done = self.counter_attack(count, blind=True)
            self.task.log_info(
                f"block_counter: char={self.name} counter={'done' if done else 'interrupted'} "
                f"total={self.task.active_time() - start:.2f}s")
            return done

    def dodge_flash(self) -> bool:
        """红闪提示：只点按一次闪避。

        优先级只高于平 A，所以调用方（平 A 入口）保证此时没有连招/技能在跑。
        """
        if not self.combat.state.active:
            return False
        start = self.task.active_time()
        ok = self.press_dodge()
        self.task.log_info(
            f"dodge_flash: char={self.name} {'sent' if ok else 'not sent'} "
            f"at {self.task.active_time() - start:.2f}s")
        return ok

    def guard_counter(self, *, dodge: bool = True, block: bool = True, count: int | None = None) -> bool:
        """黄闪专用：闪避 → 格挡 → 平 A 连点反击，返回整套是否走完。

        优先级只低于 F 破盾，所以可以打断正在进行的连招/技能/切人。整套在
        ``combo_lock`` 内跑完，反击段不接受任何插入（下一套 F 也打断不了它，
        因为 F 只在帧钩子里触发，而这里同步占住了执行权）。
        """
        if not self.combat.state.active:
            return False
        start = self.task.active_time()
        with self.combat.combo_lock():
            if dodge:
                if not self.press_dodge():
                    self.task.log_info(f"guard_counter: char={self.name} dodge not sent")
                    return False
                self.task.log_info(
                    f"guard_counter: char={self.name} dodge at {self.task.active_time() - start:.2f}s")
                if block:
                    self.sleep(self.DODGE_TO_BLOCK_DELAY)
            if block:
                if not self.press_block():
                    self.task.log_info(f"guard_counter: char={self.name} block not sent")
                    return False
                self.task.log_info(
                    f"guard_counter: char={self.name} block at {self.task.active_time() - start:.2f}s")
                self.sleep(self.BLOCK_TO_COUNTER_DELAY)
            done = self.counter_attack(count, blind=True)
            self.task.log_info(
                f"guard_counter: char={self.name} dodge={dodge} block={block} "
                f"counter={'done' if done else 'interrupted'} total={self.task.active_time() - start:.2f}s")
            return done


    def sleep(self, sec: float, check_combat: bool = True) -> None:
        self.combat.sleep(sec, check_combat=check_combat)

    def check_combat(self) -> None:
        self.combat.check_combat()

    def add_freeze_duration(self, start: float, duration: float = -1.0, freeze_time: float = 0.1) -> None:
        self.combat.add_freeze_duration(start, duration=duration, freeze_time=freeze_time)

    def time_elapsed_accounting_for_freeze(self, start: float) -> float:
        return self.combat.time_elapsed_accounting_for_freeze(start)

    def on_combat_end(self, chars: list[BaseChar]) -> None:
        """战斗正常结束时，当前出战角色可以在共享状态清理前执行收尾动作。"""

    def skip_combat_check(self) -> bool:
        return False

    def get_switch_priority(self, current_char: BaseChar | None = None) -> int:
        return SwitchPriority.NORMAL

    def wait_switch(self) -> bool:
        """返回 True 表示当前暂缓向该角色发送切入按键。"""
        return False
