from __future__ import annotations

import time
from pathlib import Path
from typing import TYPE_CHECKING

from src.char.anais import Anais
from src.char.base_char import SwitchPriority
from src.char.shalle import Shalle
from src.combat.base_scheduler import BaseScheduler
from src.combat.frame_recorder import CombatFrameRecorder
from src.image.attack_flash import FLASH_RED, FLASH_YELLOW, AttackFlashDetector
from src.image.combat_hud import last_prompt_stats

if TYPE_CHECKING:
    from src.char.base_char import BaseChar
    from src.combat.combat import Combat


class DefaultScheduler(BaseScheduler):
    """逐帧执行角色动作与轮换，优先响应首领破盾提示与敌方强力攻击提示。"""

    # F 后的独占窗口：等破盾演出结束，期间不交帧给普攻/技能/切人。
    BREAK_LOCK = 0.35
    # 破盾成功后衔接的平 A 段数。失衡期全员 ×150% 增伤，只补一下等于白扔窗口；
    # 4 次按实测节奏约 1.1s（含取帧开销），既吃满增伤又留时间给角色自己的连招。
    BREAK_FOLLOW_UP_TAPS = 4
    # 失衡窗口不足这么久时只补最短的两下，别把整个窗口耗在平 A 上。
    BREAK_FOLLOW_UP_MIN_WINDOW = 1.6
    # 敌方强力攻击的十字闪光，动作优先级：
    #   F 破盾 > 格挡 > 连招 > R/E/Q 与切人 > 闪避 > 平 A
    # 黄闪：先闪避再格挡，格挡后的一整套反击连点锁住不可打断（只被下一套 F 打断）。
    # 红闪：只在平 A 那一拍插入，闪避后照常接平 A，**绝不接格挡**；F 破盾、连招、
    #       格挡链、切人、技能演出期间出现的红光一律不闪避。
    ENABLE_BLOCK = True
    ENABLE_DODGE = True
    # 一套格挡 + 反击结束后的静默期，避免同一次攻击的多条亮线反复触发。
    BLOCK_COOLDOWN = 1.5
    # 红闪出现后，等这么久还没轮到平 A 就放弃（连招期间不该被闪避打断）。
    DODGE_WINDOW = 0.45
    DODGE_COOLDOWN = 1.2
    # 狂暴（FURY）期：Boss 连招变密，提示常被自己的特效遮住半截，所以放宽竖线
    # 覆盖率门槛；红闪的有效窗口拉长、冷却缩短，避免同一段连招漏闪。插入点仍然
    # 只有平 A 那一拍——连招/技能期间不闪避是硬规则，不因狂暴放开。
    FURY_DODGE_WINDOW = 0.6
    FURY_DODGE_COOLDOWN = 0.6
    # 比基线 MIN_COL(0.25) 再低一档，别高于它，否则狂暴期反而更难触发。
    FURY_FLASH_MIN_COL = 0.18
    FURY_FLASH_MIN_AREA = 0.0010
    # 校准期采样：战斗里每 RECORD_INTERVAL 秒存一帧到 logs/flash-sample/<战斗开始时间>/。
    # 4K 帧存一张 JPEG 约 40~80ms，是主循环里最大的单项开销（实测平 A 一拍从 0.165s
    # 涨到 0.25s），而且 2 分钟战斗就要 200MB 以上。阈值已经调稳，默认关掉；要重新
    # 标定闪避/格挡阈值时再打开，并把旧的 flash-sample 目录清掉。
    RECORD_COMBAT_FRAMES = False
    RECORD_INTERVAL = 0.25
    # 0.25s 一帧，4 分半的战斗约 1080 帧；留到 2400 帧免得长战斗被截断。
    RECORD_MAX_FRAMES = 2400
    # 检测节流：4K 帧缩到 1920 再算 HSV 约 24ms，每帧都跑会明显吃 CPU。
    # 提示线持续 0.2s 以上，50ms 一次仍有 4 次以上的命中机会。
    FLASH_POLL_INTERVAL = 0.05
    # 站场角色的 E 还剩这么多秒就绪时，先不切人：切走再切回来会白丢一整个 E。
    # 夏儿 E 是 16s 冷却，站场期间正好能打两套；艾妮丝的增益覆盖 24s，等 4s 不会断档。
    FIELD_HOLD_WINDOW = 4.0

    def __init__(self, combat: Combat) -> None:
        super().__init__(combat)
        self._opening = True
        self._break_pressed_at = -float("inf")
        self._break_lock_until = -float("inf")
        self._break_pending = False
        self._break_started_at = 0.0
        self._break_presses = 0
        self.flash = AttackFlashDetector(self._flash_dump_dir())
        self._guard_running = False
        self._burst_running = False
        self._last_poll = -float("inf")
        self._cached = None
        self._block_until = -float("inf")
        self._dodge_until = -float("inf")
        self.recorder = (CombatFrameRecorder(self.RECORD_INTERVAL, self.RECORD_MAX_FRAMES)
                         if self.RECORD_COMBAT_FRAMES else None)

    def run(self) -> None:
        previous = self.combat.frame_action
        previous_low = self.combat.low_frame_action
        self.combat.frame_action = self.try_frame_action
        self.combat.low_frame_action = self.try_dodge
        try:
            for _ in self.combat.frames():
                self.step()
        finally:
            self.combat.frame_action = previous
            self.combat.low_frame_action = previous_low
            if self.recorder is not None:
                self.recorder.close()

    def try_frame_action(self) -> bool:
        """抢占型动作，按优先级：F 破盾 → 黄闪（闪避 + 格挡 + 反击）。

        两者都能打断连招/技能/平 A，也只被更高优先级打断。整条链在这里同步走完，
        期间不再交帧给其他动作；``_guard_running`` 挡住重入，否则链里的
        sleep/取帧会再触发一次检测。全程不看 HUD（见 ``BaseChar.guard_counter``），
        演出期间队伍栏隐藏也能发出去。
        """
        features = self._poll_flash()
        if self.recorder is not None:
            self.recorder.maybe_save(self.combat.task.frame, self.combat.task.active_time(),
                                     self.flash.last, triggered=features is not None)
        if self._guard_running:
            return False
        if self._burst_running:
            # 破盾后的补刀连点正在跑：连点内部会经过帧钩子，这里必须挡住重入，
            # 否则一次平 A 会再触发一次破盾判定/格挡链，把窗口全耗在检测上。
            return False
        if self.try_break_shield():
            return True
        if features is None or features.kind != FLASH_YELLOW:
            return False
        if self.combat.task.active_time() < self._block_until:
            return False
        return self._run_flash_guard(features)

    def try_dodge(self) -> bool:
        """低优先级动作：红闪闪避，只在平 A 之前插入，且不接格挡。

        F 破盾窗口、连招（``combo_lock``）、黄闪格挡链、切人、技能演出期间都不
        闪避——这些由 ``Combat.try_dodge`` 的锁和本方法的窗口检查一起保证。
        """
        if not self.ENABLE_DODGE or self._guard_running:
            return False
        now = self.combat.task.active_time()
        if self._break_pending or now < self._break_lock_until:
            # F 破盾优先级最高，等它这口气走完再谈闪避。
            return False
        if now < self._dodge_until:
            return False
        fury = self.combat.in_fury()
        window = self.FURY_DODGE_WINDOW if fury else self.DODGE_WINDOW
        features = self.flash.recent(FLASH_RED, window)
        if features is None:
            return False
        current = self.combat.get_current_char()
        if current is None:
            return False
        self._dodge_until = now + (self.FURY_DODGE_COOLDOWN if fury else self.DODGE_COOLDOWN)
        self._release_left_button()
        done = current.dodge_flash()
        self.combat.task.log_info(
            f"dodge flash: {features.describe()} fury={fury} -> {'sent' if done else 'failed'}")
        return done

    def _poll_flash(self):
        """读一帧闪光特征。检测出错只跳过这一帧，不让整场战斗崩掉。

        节流期内直接复用上一次结果，让抢占路径和采样器看到同一帧的判定。
        """
        if not (self.ENABLE_BLOCK or self.ENABLE_DODGE or self.recorder is not None):
            return None
        if not self.combat.state.active:
            return None
        now = time.monotonic()
        if now - self._last_poll < self.FLASH_POLL_INTERVAL:
            return self._cached
        self._last_poll = now
        try:
            if self.combat.in_fury():
                self._cached = self.flash.poll(self.combat.task.frame,
                                               min_col=self.FURY_FLASH_MIN_COL,
                                               min_area=self.FURY_FLASH_MIN_AREA)
            else:
                self._cached = self.flash.poll(self.combat.task.frame)
        except Exception as exc:
            self.combat.task.log_warning(f"attack flash detect failed: {exc}")
            self._cached = None
        return self._cached

    def _run_flash_guard(self, features) -> bool:
        """黄闪：闪避 → 格挡 → 反击连点，整套在 ``combo_lock`` 内跑完。"""
        current = self.combat.get_current_char()
        if current is None:
            return False
        self._guard_running = True
        try:
            # 重击/平 A 期间左键是按住状态，先松开再闪避/格挡，否则输入会被长按吃掉。
            self._release_left_button()
            done = current.guard_counter()
        finally:
            self._guard_running = False
            self._block_until = self.combat.task.active_time() + self.BLOCK_COOLDOWN
        self.combat.task.log_info(
            f"flash guard: {features.describe()} -> {'done' if done else 'failed'}")
        return True

    def _release_left_button(self) -> None:
        try:
            self.combat.task.executor.interaction.mouse_up(key="left")
        except Exception as exc:
            self.combat.task.log_debug(f"release left button failed: {exc}")

    @staticmethod
    def _flash_dump_dir() -> Path | None:
        """把触发闪光的那一帧存到截图目录下的 flash/，方便回看阈值。"""
        try:
            from ok import og

            folder = og.ok.screenshot.screenshot_folder
        except Exception:
            return None
        return Path(folder) / "flash" if folder else None

    def try_break_shield(self) -> bool:
        """破盾优先级最高：可以打断任何动作，也不允许被任何动作打断。

        按 F 后独占一个 ``BREAK_LOCK`` 窗口（普攻、技能、切人都不交帧）；提示仍未
        消失说明这次输入被演出挡住，在窗口结束后重按 F；提示消失才算破盾成功，
        紧接着补一记小平 A。
        """
        task = self.combat.task
        now = task.active_time()
        prompt = self.combat.state.boss.can_break_shield
        if now < self._break_lock_until:
            return True
        if self._break_pending:
            if prompt:
                if now - self._break_pressed_at >= self.BREAK_LOCK:
                    self._break_pressed_at = now
                    self._break_lock_until = now + self.BREAK_LOCK
                    self._press_break(task, prompt_alive=now - self._break_started_at)
                return True
            self._break_pending = False
            task.log_info(f"break shield: done {now - self._break_started_at:.2f}s after "
                          f"{self._break_presses} press(es) -> follow-up taps")
            self._break_follow_up()
            return True
        if not prompt:
            return False
        self._break_started_at = now
        self._break_presses = 0
        self._break_pressed_at = now
        self._break_lock_until = now + self.BREAK_LOCK
        self._break_pending = True
        self._press_break(task, prompt_alive=0.0)
        return True

    def _break_follow_up(self) -> None:
        """破盾成功后的平 A 补刀。

        失衡期（BREAK）全员 ×150% 增伤，破盾那一瞬是整场伤害最高的窗口，原来只补
        一记 0.05s 的短点击，等于把窗口让掉了。这里按实测平 A 节奏连点，段数随剩余
        窗口收缩：窗口不够就只补两下，把时间留给角色自己的 E/重击。

        整段在 ``combo_lock`` 内跑完（不接受切人），并用 ``_burst_running`` 挡住帧
        钩子重入——连点内部每帧都会走 ``handle_frame_action``。
        """
        current = self.combat.get_current_char()
        if current is None:
            return
        now = self.combat.task.active_time()
        remaining = self.combat.state.broken_until - now
        taps = self.BREAK_FOLLOW_UP_TAPS
        if remaining < self.BREAK_FOLLOW_UP_MIN_WINDOW:
            taps = 2
        self.combat.task.log_info(
            f"break follow-up: char={current.name} taps={taps} "
            f"break_window_left={remaining:.2f}s")
        self._release_left_button()
        self._burst_running = True
        try:
            with self.combat.combo_lock():
                current.tap_attack(taps)
        finally:
            self._burst_running = False

    def _press_break(self, task, prompt_alive: float) -> None:
        """每次按 F 都记账：漏按和重按都靠这条日志回看。

        F 之前先松左键——重击是长按左键，按键事件会排在按住状态后面被吞掉
        （日志里出现过 press f 早于 hold_attack up 24ms 的情况）。
        """
        self._break_presses += 1
        f, base, gold, bright = last_prompt_stats()
        task.log_info(f"break shield: press f #{self._break_presses} "
                      f"(prompt alive {prompt_alive:.2f}s) f={f:.0f} base={base:.0f} "
                      f"gain={f - base:.0f} gold={gold:.2f} bright={bright:.2f}")
        self._release_left_button()
        task.send_key("f")

    def step(self) -> None:
        combat = self.combat
        current = combat.get_current_char()
        if current is None:
            combat.raise_not_in_combat("cannot find current char")
        if self._opening:
            self._opening = False
            opener = self.choose_opener(current)
            if opener is not current:
                combat.switch_to(opener)
                return
        current.perform()
        if not combat.state.active or combat.get_current_char() is not current:
            return
        target = self.choose_switch_target(current)
        if target is not None and self.hold_field_for_skill(current, target):
            target = None
        if target is None:
            combat.sleep(0.1)
        else:
            combat.task.log_info(
                f"scheduler switch: {current.name} -> {target.name} "
                f"at t={combat.task.active_time() - combat.state.started_at:.2f}s")
            combat.switch_to(target)

    def hold_field_for_skill(self, current: BaseChar, target: BaseChar | None = None) -> bool:
        """站场角色的 E 马上就好时先留在场上，别为了切人把这一套技能让掉。

        MUST 级请求（狂暴期的阿比）不受这条约束：破盾收益比一个 E 大。
        """
        if current is not self.field_holder():
            return False
        if target is not None and target.get_switch_priority(current_char=current) >= SwitchPriority.MUST:
            return False
        remaining = current.skill_cd_remaining("e")
        return 0.0 < remaining <= self.FIELD_HOLD_WINDOW

    def choose_opener(self, current: BaseChar) -> BaseChar:
        """开场先切辅助位艾妮丝放技能加 buff，之后交回常规轮换。"""
        buff = self.combat.has_char(Anais) or self.combat.has_char("Anais")
        if buff is not None and buff is not current:
            return buff
        if current.defer_opening:
            target = self.choose_switch_target(current)
            if target is not None and not target.defer_opening:
                return target
        return current

    def field_holder(self) -> BaseChar | None:
        """默认站场角色：没有任何人有技能可放时，由她留在场上一直平 A。"""
        return self.combat.has_char(Shalle) or self.combat.has_char("Shalle")

    def choose_switch_target(self, current: BaseChar) -> BaseChar | None:
        """优先级最高的一组中优先选冷却已结束、最久未上场的角色，平局按槽位。

        辅助位和破盾手只在各自窗口内主动申请上场（返回 HIGH），其余时间返回 NO，
        所以候选为空就是「谁都没技能」——这时交回站场角色，避免他俩在场上空挥。
        同优先级里先挑「切过去能触发入场协技」的：夏儿踏步、阿比咆哮都挂在切入上。
        未绑定（``BaseChar``，头像没识别出来）的槽位不参与候选：它恒返回 NORMAL，
        两边互相候选就成了每 0.6s 切一次的死循环，人站着不动。
        """
        candidates = []
        frame = self.combat.task.frame
        for char in self.combat.chars:
            if char is current or char.is_unknown:
                continue
            priority = char.get_switch_priority(current_char=current)
            if priority > SwitchPriority.NO:
                assist_bonus = char.ASSIST_TRIGGER == "in" and char.assist_ready(frame)
                rank = (-priority, not assist_bonus, self.combat.on_switch_cooldown(char),
                        char.last_switch_in_time, char.index)
                candidates.append((rank, char))
        if candidates:
            return min(candidates, key=lambda candidate: candidate[0])[1]
        holder = self.field_holder()
        if holder is not None and holder is not current and not holder.is_unknown:
            return holder
        return None
