from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from inspect import isabstract, signature
from math import inf
from threading import Lock
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, NoReturn, overload

from ok import BaseScene, TaskDisabledException, WaitFailedException

from src.char import BASE_CHAR_NAME, normalize_binding_name
from src.char.base_char import BaseChar
from src.combat.activity import set_combat_active
from src.combat.base_scheduler import BaseScheduler
from src.combat.combat_state import CombatOutcome, CombatResult, CombatState, SlotState
from src.combat.team_manager import TeamManager, TeamSlot
from src.combat.team_manager import team_manager as default_team_manager
from src.image.combat_hud import (
    BossState,
    battle_visible as battle_hud_visible,
    enemy_bar_visible,
    read_boss_state,
)
from src.image.team_portraits import SLOT_COUNT

if TYPE_CHECKING:
    import numpy as np

    from src.core.base_game_task import BaseGameTask


class CombatTeamError(ValueError):
    """识别到的队伍无法为调度器唯一确定所需角色。"""


class NotInCombatException(Exception):
    """战斗结束，中断正在执行的动作。"""


class CharDeadException(NotInCombatException):
    """战斗因角色阵亡而中断。"""


class SwitchTimeoutException(NotInCombatException):
    """等待 HUD 确认切人超时。"""


class CombatScene(BaseScene):
    """可选的单帧检测缓存。共享执行器上的不同 Combat 各自缓存检测结果。"""

    def __init__(self) -> None:
        self.checked: set[Combat] = set()

    def reset(self) -> None:
        self.checked.clear()


class Combat:
    """使用宿主任务的取帧、计时和输入能力，管理一支队伍的战斗生命周期。"""

    FREEZE_HISTORY_WINDOW = 60.0
    # v0.9.3：演出遮住 HUD 时的容忍上限；正常画面下确认脱战需要的静止窗口。
    HUD_HIDE_TIMEOUT = 6.0
    COMBAT_EXIT_DELAY = 0.8

    def __init__(
        self,
        task: BaseGameTask,
        meta: dict[str, Any] | None = None,
        *,
        team_manager: TeamManager | None = None,
        detect_in_combat: Callable[[], bool] | None = None,
    ) -> None:
        self.task = task
        self.team_manager = team_manager if team_manager is not None else default_team_manager
        # v0.9.0 起官方把入战数据改成「战斗方案」，调用侧统一写成 Combat(task)。
        # 未显式传 meta 时跟随当前所选方案：默认方案即本仓库的 DefaultScheduler + 全角色，
        # 与 v0.8.x 里 Combat(task, META) 的行为一致。
        self._plan_stack = ExitStack()
        self._use_selected_plan = meta is None
        if meta is None:
            try:
                from src.combat.registry import load_plan, selected_plan

                meta = self._plan_stack.enter_context(load_plan(selected_plan()))
            except Exception as exc:  # noqa: BLE001 - 方案目录损坏时给出可读提示
                self._plan_stack.close()
                raise CombatTeamError(f"加载战斗方案失败。{exc}") from exc
        if not isinstance(meta, dict):
            raise TypeError("Combat metadata must be a dictionary")
        self.meta = meta.copy()
        if missing := {"scheduler", "chars"} - self.meta.keys():
            raise ValueError(f"Missing combat metadata keys: {', '.join(sorted(missing))}")
        try:
            self.meta["chars"] = tuple(self.meta["chars"])
        except TypeError as exc:
            raise TypeError("Combat metadata 'chars' must be an iterable of character entries") from exc
        self.char_overrides = self._resolve_chars(self.meta["chars"])
        self._scheduler_factory: Callable[[Combat], BaseScheduler] = self.meta["scheduler"]
        self._validate_scheduler_factory()
        self._scheduler: BaseScheduler | None = None
        self.frame_action: Callable[[], bool] | None = None
        # 低优先级动作（闪避）：只在平 A 这类低价值动作前调用，不打断连招/技能。
        self.low_frame_action: Callable[[], bool] | None = None
        self._dispatch_lock = Lock()
        self.state = CombatState()
        self.last_result: CombatResult | None = None
        self.chars: list[BaseChar] = []
        self._detector = detect_in_combat if detect_in_combat is not None else getattr(task, "detect_in_combat", None)
        self._last_battle_hud = -inf
        # v0.9.3：队伍栏恢复后的脱战确认起点；None 表示还没开始确认。
        self._exit_check_since: float | None = None
        self.combat_end_condition: Callable[[], bool] | None = None
        self.sleep_check_interval = 0.4
        self.switch_char_time_out = 5.0
        self.switch_key_interval = 0.1
        self.switch_poll_interval = 0.1
        self.switch_cd = 1.0
        # 连续这么多次切人超时才判定脱战；单次超时留在当前角色继续输出。
        self.SWITCH_TIMEOUT_LIMIT = 3
        self._switch_timeouts = 0
        self.wait_combat_interval = 0.02
        # 视野内没有敌人时转动视角搜索。累计转满 rotate_search_limit 度仍看不到
        # 敌方血条就停止转动；副本是否结束由游戏自己判定（怪物清空后自动结算），
        # 这里不主动脱战。
        self.search_enemy_by_rotating = True
        # 血条消失后的观察期，避免技能特效遮住血条时立刻开始转镜头。
        self.rotate_grace = 2.0
        self.rotate_step_degrees = 60.0
        self.rotate_pixels_per_degree = 5.0
        self.rotate_interval = 0.6
        self.rotate_search_limit = 720.0
        self._searched_degrees = 0.0
        self._last_rotate = -inf
        self._last_enemy_seen = -inf
        self.search_exhausted = False
        # 连招锁：E 后整套连招执行期间不接受切人，只有破盾（帧抢占）能打断。
        self._combo_depth = 0
        # 入战读队伍：过渡帧会把头像读成「默认」，多取几帧；仍读不全就沿用上一场。
        self._team_names: tuple[str, ...] = ()
        self._team_confirmed_at = -inf

    def _resolve_chars(self, chars: tuple[type[BaseChar] | None, ...]) -> Mapping[str, type[BaseChar]]:
        if len(chars) != SLOT_COUNT:
            raise ValueError(f"Combat metadata requires exactly {SLOT_COUNT} character entries")
        overrides = {}
        for char in chars:
            if char is None:
                continue
            if not isinstance(char, type) or not issubclass(char, BaseChar) or isabstract(char):
                raise TypeError("A combat character must be a concrete BaseChar subclass or None")
            if normalize_binding_name(char.__name__) == BASE_CHAR_NAME:
                raise ValueError("Use None for an unrestricted character")
            name = self.team_manager.factory.name_for_behavior(char)
            if name in overrides:
                raise ValueError(f"Duplicate character in combat metadata: {name}")
            overrides[name] = char
        return MappingProxyType(overrides)

    @property
    def scheduler(self) -> BaseScheduler | None:
        """本场调度器，从开始调度到收尾结束期间可用。"""
        return self._scheduler

    def _validate_scheduler_factory(self) -> None:
        factory = self._scheduler_factory
        if not callable(factory):
            raise TypeError("scheduler must be a BaseScheduler class or factory")
        if isinstance(factory, type) and (not issubclass(factory, BaseScheduler) or isabstract(factory)):
            raise TypeError("scheduler must be a concrete BaseScheduler class")
        try:
            factory_signature = signature(factory)
        except (TypeError, ValueError):
            # 部分扩展类型不公开签名，实际调用时由 Python 检查参数。
            return
        try:
            factory_signature.bind(self)
        except TypeError as exc:
            raise TypeError("scheduler factory must accept a Combat argument") from exc

    def _create_scheduler(self) -> BaseScheduler:
        scheduler = self._scheduler_factory(self)
        if not isinstance(scheduler, BaseScheduler):
            raise TypeError("scheduler factory must return a BaseScheduler")
        if getattr(scheduler, "combat", None) is not self:
            raise ValueError("scheduler must be bound to the Combat passed to the factory")
        if scheduler._dispatched:
            raise ValueError("scheduler factory must return a new instance for each fight")
        scheduler._dispatched = True
        return scheduler

    def validate_team(self, slots: Sequence[TeamSlot]) -> None:
        """在实例化队员前检查实机队伍是否与元数据匹配。"""
        # 官方 v0.9.2：三名角色全是「默认」时直接终止，别对着无角色加成的队伍打空。
        if len(slots) == SLOT_COUNT and all(slot.char_name == BASE_CHAR_NAME for slot in slots):
            raise CombatTeamError(
                self.task.tr("队伍中的三名角色均为「默认」，任务已停止。请在「角色管理」中截图并绑定至少一名角色后重试。")
            )
        recognized = set()
        for slot in slots:
            identity = slot.char_name if slot.char_name != BASE_CHAR_NAME else slot.template_id
            if identity is None:
                continue
            if identity in recognized:
                raise CombatTeamError(f"Duplicate character in detected team: {identity}")
            recognized.add(identity)
        missing = self.char_overrides.keys() - recognized
        if missing:
            raise CombatTeamError(f"Required character missing from detected team: {', '.join(sorted(missing))}")

    def enemy_visible(self, frame=None) -> bool:
        """当前画面里是否还有敌方血条。

        蓄力类动作会用它判断目标是不是已经被清完，避免对着空气按满一整段。
        """
        return enemy_bar_visible(self.task.frame if frame is None else frame)

    def _record_battle_hud(self) -> None:
        """统一记录「最后一次看到战斗界面」的时刻，脱战计时都从这里起算。"""
        self._last_battle_hud = self.task.active_time()
        self._exit_check_since = self._last_battle_hud

    def detect_in_combat(self) -> bool:
        """场景可覆盖默认的委托倒计时与敌方血条判据。"""
        if self._detector is not None:
            return self._detector()
        frame = self.task.frame
        now = self.task.active_time()
        enemy_visible = enemy_bar_visible(frame)
        # v0.9.3：battle_visible 把「首领血条外框」也算作战斗仍在（残血时红条只剩几像素、
        # 扣血闪光还会把它盖住），否则打大世界 boss 会在残血阶段误判脱战。
        hud_battle = battle_hud_visible(frame)
        if enemy_visible:
            if self._searched_degrees:
                self.task.log_info(f"enemy found after rotating {self._searched_degrees:.0f} degrees")
            self._last_enemy_seen = now
            self._searched_degrees = 0.0
            self.search_exhausted = False
        if hud_battle:
            self._record_battle_hud()
        if not self.state.active:
            return hud_battle
        # 星决技演出隐藏整个 HUD。队伍仍可见时只容忍短暂的转镜头和换波。
        hud_visible, _, count = self.team_manager.team_state(frame)
        if self.search_enemy(now, enemy_visible=enemy_visible, hud_visible=hud_visible,
                             battle_visible=hud_battle):
            return True
        if not hud_visible or count < len(self.chars):
            # 演出中偶尔只读得到一个槽位，不能用它给战斗无限续期。
            self._exit_check_since = None
            return now - self._last_battle_hud < self.HUD_HIDE_TIMEOUT
        # 队伍可能先于首领血条恢复，演出时间不能算进正常画面的脱战确认时间。
        if self._exit_check_since is None:
            self._exit_check_since = now
        return now - self._exit_check_since < self.COMBAT_EXIT_DELAY

    def search_enemy(self, now: float, *, enemy_visible: bool, hud_visible: bool,
                     battle_visible: bool) -> bool:
        """视野内看不到敌方血条时转动视角寻找，返回 True 表示搜索接管本帧判定。

        只在队伍 HUD 可见（可控状态）且倒计时还在（副本战斗未结束）时转动；累计
        转满 ``rotate_search_limit`` 度仍没有敌人就停止转动，脱战仍按原有判据，
        由游戏在怪物清空后自行结算。
        """
        if not self.search_enemy_by_rotating or enemy_visible or not hud_visible:
            return False
        if self.search_exhausted:
            return False
        if now - self._last_enemy_seen < self.rotate_grace:
            # 观察期内先别转，仍在计时说明战斗没结束，保持现状。
            return battle_visible
        self._last_battle_hud = now
        if now - self._last_rotate < self.rotate_interval:
            return True
        if self._searched_degrees >= self.rotate_search_limit:
            self.search_exhausted = True
            self.task.log_info(
                f"rotated {self._searched_degrees:.0f} degrees without enemy, stop searching")
            return False
        if not self._searched_degrees:
            self.task.log_info(
                f"no enemy in view, rotate to search (up to {self.rotate_search_limit:.0f} degrees)")
        self._last_rotate = now
        self.rotate_camera(self.rotate_step_degrees)
        self._searched_degrees += self.rotate_step_degrees
        return True

    def rotate_camera(self, degrees: float) -> None:
        """横向转动视角。缩放到 1920 宽后按 rotate_pixels_per_degree 换算位移。"""
        pixels = round(degrees * self.rotate_pixels_per_degree)
        if not pixels:
            return
        self.task.active_and_send_mouse_delta(
            dx=pixels, dy=0, activate=False, steps=max(3, abs(pixels) // 40), delay=0.01,
        )

    def detect_enter_combat(self) -> bool:
        return self.detect_in_combat()

    def on_combat_check(self) -> bool:
        return True

    def is_char_dead(self) -> bool:
        return False

    def on_wait_combat_tick(self) -> None:
        """等待入战期间每帧触发，可用于索敌或移动。"""

    def acquire_target(self) -> np.ndarray:
        """大世界接敌时按一次中键索敌，返回镜头转向后的新帧。"""
        self.task.middle_click(name="acquire target", down_time=0.05, after_sleep=0.20)
        return self.task.next_frame()

    def send_switch_char_key(self, target: BaseChar) -> None:
        self.task.send_key(str(target.index + 1))

    def add_freeze_duration(self, start: float, duration: float = -1.0, freeze_time: float = 0.1) -> None:
        now = self.task.active_time()
        if duration < 0:
            duration = now - start
        if start >= 0 and duration > freeze_time:
            history = self.state.freeze_durations
            cutoff = now - self.FREEZE_HISTORY_WINDOW
            history[:] = [item for item in history if item[0] > cutoff]
            history.append((start, duration, freeze_time))

    def time_elapsed_accounting_for_freeze(self, start: float) -> float:
        if start < 0:
            return 10000.0
        frozen = sum(duration - freeze_time for since, duration, freeze_time in self.state.freeze_durations
                     if start < since)
        return max(0.0, self.task.active_time() - start - frozen)

    def on_switch_cooldown(self, char: BaseChar) -> bool:
        last = self.slot_state(char).last_switch_time
        return self.switch_cd > 0 and last >= 0 and self.time_elapsed_accounting_for_freeze(last) <= self.switch_cd

    def slot_state(self, char: BaseChar) -> SlotState:
        if not 0 <= char.index < len(self.chars) or self.chars[char.index] is not char:
            raise ValueError("Character is not in this combat's team")
        return self.state.slots[char.index]

    def record_perform(self, char: BaseChar) -> None:
        self.slot_state(char).last_perform = self.task.active_time()

    def allies_acted_since(self, char: BaseChar, since: float, *,
                          predicate: Callable[[BaseChar], bool] | None = None) -> bool:
        """所选队友是否都在 since 之后完成过行动。没有符合条件的队友时为真。"""
        self.slot_state(char)
        return all(ally.last_perform_end >= 0 and ally.last_perform_end > since for ally in self.chars
                   if ally is not char and (predicate is None or predicate(ally)))

    def load_chars(self) -> bool:
        """从同一帧识别队伍并初始化所有槽位，只在配队变化时报告角色名。"""
        frame = self.task.frame
        in_team, index, count = self.team_manager.team_state(frame)
        if not in_team or not 0 <= index < count <= SLOT_COUNT:
            return False
        previous = self.chars
        chars = self.read_team(count, previous)
        if chars is None:
            return False
        now = self.task.active_time()
        self._last_enemy_seen = now
        self._searched_degrees = 0.0
        self._last_rotate = -inf
        self.search_exhausted = False
        self.chars = chars
        self._switch_timeouts = 0
        if all(char.char_name != BASE_CHAR_NAME for char in chars):
            # 只记住真正读全的队伍：后面某场入战读成「默认」时，用它兜住。
            self._team_names = tuple(char.char_name for char in chars)
            self._team_confirmed_at = now
        self.state.reset_team(count)
        self.state.end_reason = ""
        self.state.started_at = now
        self.state.set_current(index, now)
        self.state.read_hud(frame, now)
        # 战斗期间关掉自动疾跑：它注入的 Shift 会把闪避吃掉。
        set_combat_active(True)
        if chars != previous:
            names = [self.task.tr(self.team_manager.factory.display_msgid(char.char_name)) for char in chars]
            self.task.info_set("Chars", ", ".join(names))
            for char in chars:
                self.task.log_info(f"loaded char[{char.index}]={char.char_name} conf={char.confidence:.2f}")
        return True

    # 入战第一帧常常落在切人动画、黑屏过渡或首领演出上：队伍栏边框还在，
    # 头像却是半透明的，三个槽位会读成「默认」。连读几帧取最好的一次。
    TEAM_READ_RETRY = 0.12
    TEAM_READ_WINDOW = 1.2
    # 读不全时沿用上一场已确认的队伍，但只认这么久以内的（换配队后别认错人）。
    TEAM_RECALL_WINDOW = 300.0

    def read_team(self, count: int, previous: list[BaseChar]) -> list[BaseChar] | None:
        """把入战的三个槽位读稳，读不全时回退到上一场已确认的角色名。

        识别失败降级成 ``BaseChar`` 的后果很重：它没有技能数据、恒返回 NORMAL
        优先级，调度器会在两个这样的槽位之间每 0.6 秒互切一次，看起来就是
        「一直切人、原地不动」。所以宁可多等几帧，也不接受半成品队伍。
        """
        deadline = self.task.active_time() + self.TEAM_READ_WINDOW
        best: list[BaseChar] | None = None
        best_score = -1.0
        last_error: CombatTeamError | None = None
        while True:
            frame = self.task.frame
            in_team, index, now_count = self.team_manager.team_state(frame)
            if in_team and now_count == count and 0 <= index < count:
                try:
                    chars = self.team_manager.instantiate(self, frame, count, previous)
                except CombatTeamError as exc:
                    # 过渡帧里「三名角色全是默认」也会触发校验，等下一帧再看。
                    # 真缺角色的话重试到超时后照样抛出去，语义不变。
                    last_error, chars = exc, None
                if chars is not None:
                    recognized = sum(char.confidence for char in chars)
                    complete = all(char.char_name != BASE_CHAR_NAME for char in chars)
                    score = recognized + (1.0 if complete else 0.0)
                    if score > best_score:
                        best, best_score = chars, score
                    if complete:
                        break
            if self.task.active_time() >= deadline:
                break
            self.task.sleep(self.TEAM_READ_RETRY, check_combat=False)
        if best is None:
            if last_error is not None:
                raise last_error
            return None
        return self.recall_team(best, previous)

    def recall_team(self, chars: list[BaseChar], previous: list[BaseChar]) -> list[BaseChar]:
        """把读成「默认」的槽位换回上一场确认过的角色，避免整场带着空壳打。"""
        if self.char_overrides:
            # 方案点名了角色：缺人必须照原逻辑报错，别用上一场顶替。
            return chars
        names = self._team_names
        if (len(names) != len(chars)
                or self.task.active_time() - self._team_confirmed_at > self.TEAM_RECALL_WINDOW):
            return chars
        factory = self.team_manager.factory
        recalled = list(chars)
        applied = []
        for i, char in enumerate(chars):
            name = names[i]
            if char.char_name != BASE_CHAR_NAME or name == BASE_CHAR_NAME or factory.get_spec(name) is None:
                continue
            recalled[i] = factory.create(self, i, name, char.confidence or 0.5,
                                         previous[i] if i < len(previous) else None)
            applied.append(f"slot{i}={name}")
        if applied:
            self.task.log_info(f"team recall: {', '.join(applied)} (portrait unreadable this frame)")
        return recalled


    def get_current_char(self) -> BaseChar | None:
        index = self.state.current_index
        return self.chars[index] if index is not None else None

    def has_char(self, char_cls: type[BaseChar] | str) -> BaseChar | None:
        for char in self.chars:
            if isinstance(char_cls, str):
                if char.char_name == char_cls:
                    return char
            elif isinstance(char, char_cls):
                return char
        return None

    @overload
    def require_char[T: BaseChar](self, char_cls: type[T]) -> T: ...

    @overload
    def require_char(self, char_cls: str) -> BaseChar: ...

    def require_char(self, char_cls: type[BaseChar] | str) -> BaseChar:
        """供调度器按类或稳定名取得实际槽位的队员。"""
        name = char_cls if isinstance(char_cls, str) else self.team_manager.factory.name_for_behavior(char_cls)
        matches = [char for char in self.chars if char.char_name == name]
        if not matches:
            raise CombatTeamError(f"Character missing from combat team: {name}")
        if len(matches) > 1:
            raise CombatTeamError(f"Character is ambiguous in combat team: {name}")
        char = matches[0]
        if isinstance(char_cls, type) and not isinstance(char, char_cls):
            raise CombatTeamError(f"{name} uses {char.name}, expected {char_cls.__name__}")
        return char

    def update_state(self, frame: np.ndarray | None = None) -> BaseChar | None:
        """从同一帧更新槽位、元素印记和首领状态。演出期间保留已确认的队员和印记。"""
        if frame is None:
            frame = self.task.frame
        in_team, index, count = self.team_manager.team_state(frame)
        now = self.task.active_time()
        if not in_team or count != len(self.chars) or not 0 <= index < count:
            # 队伍 HUD 抖动时仍读破盾提示，否则盾徽期间正好失配会漏按 F。
            # 破盾只在 handle_frame_action 内触发，此时 state.active 必为 True，不会误按。
            self.state.boss = read_boss_state(frame) if self.state.active else BossState()
            return None
        self.state.set_current(index, now)
        self.state.read_hud(frame, now)
        return self.chars[index]

    def in_break_window(self) -> bool:
        """首领刚被破盾、正处在失衡增伤期（BREAK）。"""
        return self.state.active and self.task.active_time() < self.state.broken_until

    def in_fury(self) -> bool:
        """首领处于狂暴（FURY）：攻击更密，需要更主动的闪避。"""
        return self.state.active and self.task.active_time() < self.state.fury_until

    def handle_frame_action(self) -> bool:
        """调度器可以消费当前帧，在技能、普攻或切人之前插入优先动作。"""
        return self.state.active and self.frame_action is not None and self.frame_action()

    def try_dodge(self) -> bool:
        """低优先级动作入口：闪避只在平 A 之前尝试。

        优先级是 F 破盾 > 格挡 > 连招 > R/E/Q 与切人 > 闪避 > 平 A，所以连招
        （``combo_lock``，含重击、反击连点）期间一律不闪避，只把「平 A 那一拍」
        让给闪避。切人和技能走各自的循环，本来就不经过这里。
        """
        if not self.state.active or self.low_frame_action is None:
            return False
        if self.combo_locked:
            return False
        return self.low_frame_action()

    @property
    def combo_locked(self) -> bool:
        """连招独占期内不接受切人。"""
        return self._combo_depth > 0

    @contextmanager
    def combo_lock(self):
        """包住一套连招：期间切人被拒绝，只有破盾提示能通过帧抢占打断。"""
        self._combo_depth += 1
        try:
            yield
        finally:
            self._combo_depth = max(0, self._combo_depth - 1)

    def _leave(self, reason: str) -> bool:
        self.state.active = False
        self.state.skip_combat_check = False
        self.state.end_reason = reason
        self.state.clear_hud()
        # 释放所选方案的上下文（自定义方案的延迟导入靠它维持）。
        self._plan_stack.close()
        # 脱战恢复自动疾跑。
        set_combat_active(False)
        if isinstance(scene := self.task.scene, CombatScene):
            scene.checked.discard(self)
        return False

    def reset_combat_state(self, reason: str = "combat reset") -> None:
        self._leave(reason)
        self.chars = []
        self.state.reset_team(0)

    def _check_in_combat(self) -> bool:
        scene = self.task.scene
        if self.state.active:
            if isinstance(scene, CombatScene) and self in scene.checked:
                return True
            current = self.get_current_char()
            if current is None or not current.skip_combat_check():
                if not self.on_combat_check():
                    self.task.log_info("on_combat_check failed")
                    return self._leave("on_combat_check failed")
                if self.combat_end_condition is not None and self.combat_end_condition():
                    return self._leave("end condition reached")
                if not self.detect_in_combat():
                    return self._leave("combat ended")
        elif self.detect_enter_combat() and self.load_chars():
            self.state.active = True
        else:
            return False
        if isinstance(scene, CombatScene):
            scene.checked.add(self)
        return True

    def in_combat(self) -> bool:
        """检测入战或脱战，保护检测期间的框架 sleep 回调免于重入。"""
        previous = self.task.in_sleep_check
        self.task.in_sleep_check = True
        try:
            return self._check_in_combat()
        except (TaskDisabledException, NotInCombatException, NotImplementedError, CombatTeamError):
            raise
        except Exception as exc:
            self.task.logger.error("combat detection failed", exc)
            return self._leave("combat detection failed")
        finally:
            self.task.in_sleep_check = previous

    def check_combat(self) -> None:
        if self.state.active and not self.state.skip_combat_check and not self.in_combat():
            self.raise_not_in_combat(self.state.end_reason)

    def raise_not_in_combat(
        self, message: str, *, error_type: type[NotInCombatException] = NotInCombatException,
    ) -> NoReturn:
        self.task.logger.info(message)
        dead = self.is_char_dead()
        self._leave(message)
        if dead:
            raise CharDeadException(message)
        raise error_type(message)

    def sleep_check(self) -> None:
        """ok-script 在调用此守卫前已获取新帧。"""
        if self.state.active and not self.state.skip_combat_check:
            self.update_state()
            self.check_combat()
            self.handle_frame_action()

    def sleep(self, seconds: float, check_combat: bool = True) -> None:
        previous = self.state.skip_combat_check
        if not check_combat:
            self.state.skip_combat_check = True
        try:
            with self.task.use_sleep_check(self.sleep_check, self.sleep_check_interval):
                self.task.sleep(seconds)
        finally:
            self.state.skip_combat_check = previous

    def switch_to(self, target: BaseChar, post_action: Callable[[BaseChar], object] | None = None) -> BaseChar:
        """切到指定队员，等待 HUD 确认后再返回。调度器决定目标与后续动作。"""
        self.slot_state(target)
        if self.combo_locked:
            # 连招独占期不接受切人：否则切过去放技能就等于打断了当前连招。
            self.task.log_debug(f"switch to {target} refused: combo in progress")
            return self.get_current_char() or target
        current = self.get_current_char()
        last_send = -1.0
        # v0.9.3：演出时无法切人，所以超时按「HUD 可见的实际时间」扣，而不是墙钟；
        # 总等待仍封顶在 switch_char_time_out + HUD_HIDE_TIMEOUT。
        remaining = self.switch_char_time_out
        visible_since = self.task.active_time()
        for frame in self.task.loop(time_out=self.switch_char_time_out + self.HUD_HIDE_TIMEOUT,
                                    raise_if_time_out=False):
            observed = self.update_state(frame)
            now = self.task.active_time()
            if visible_since is not None:
                remaining -= now - visible_since
            visible_since = now if observed is not None else None
            if remaining <= 0 and observed is not target:
                break
            if self.handle_frame_action():
                self.check_combat()
                continue
            if observed is target:
                self._switch_timeouts = 0
                if post_action is not None:
                    post_action(target)
                return target
            self.check_combat()
            if observed is None:
                continue
            if target.wait_switch():
                self.sleep(self.switch_poll_interval)
                continue
            if last_send < 0 or now - last_send >= self.switch_key_interval:
                self.send_switch_char_key(target)
                last_send = now
        # 一次超时多半是游戏正在过场/加载，按键被吞掉（实测换场景后 5s 内 HUD
        # 一直停在旧角色）。直接把整场战斗作废重来代价更大——重入战又容易读到
        # 半透明的队伍栏。连着几次都切不过去才算真的脱战。
        self._switch_timeouts += 1
        if self._switch_timeouts < self.SWITCH_TIMEOUT_LIMIT:
            self.task.log_warning(
                f"switch chars timeout #{self._switch_timeouts}: {current} -> {target} "
                f"({self.switch_char_time_out:.1f}s), staying on current")
            return self.get_current_char() or target
        self.raise_not_in_combat(f"failed switch chars {current} -> {target}", error_type=SwitchTimeoutException)

    def wait_combat(self, time_out: float = 10.0, raise_if_not_found: bool = True) -> bool:
        for _ in self.task.loop(time_out=time_out, raise_if_time_out=False):
            if self.in_combat():
                return True
            self.on_wait_combat_tick()
            if self.wait_combat_interval > 0:
                self.task.sleep(self.wait_combat_interval)
        if raise_if_not_found:
            raise WaitFailedException("wait_combat timed out")
        return False

    def frames(self) -> Iterator[np.ndarray]:
        """每次调度前提供新帧及更新后的队伍状态，直到本场战斗结束。"""
        if not self.state.active:
            return
        for frame in self.task.loop(time_out=inf):
            self.update_state(frame)
            if not self.in_combat():
                if self.is_char_dead():
                    raise CharDeadException(self.state.end_reason)
                return
            if not self.handle_frame_action():
                yield frame
            if not self.state.active:
                return

    def combat_once(self, wait_combat_time: float = 0.0, raise_if_not_found: bool = True) -> bool:
        if not self._dispatch_lock.acquire(blocking=False):
            raise RuntimeError("combat_once is already running for this Combat")
        try:
            return self._dispatch_combat(wait_combat_time, raise_if_not_found)
        finally:
            self._scheduler = None
            self._dispatch_lock.release()

    def _dispatch_combat(self, wait_combat_time: float, raise_if_not_found: bool) -> bool:
        entered = False
        started_at = 0.0
        outcome = CombatOutcome.NOT_ENTERED
        reason = "wait_combat timed out" if wait_combat_time > 0 else "not in combat"
        try:
            try:
                with self.task.use_sleep_check(self.sleep_check, self.sleep_check_interval):
                    entered = (self.wait_combat(wait_combat_time, False) if wait_combat_time > 0 else self.in_combat())
                    if not entered:
                        if raise_if_not_found:
                            raise WaitFailedException(reason)
                        return False
                    started_at = self.state.started_at
                    self._scheduler = self._create_scheduler()
                    self._scheduler.run()
                    outcome = CombatOutcome.SCHEDULER_RETURNED if self.state.active else CombatOutcome.ENDED
                    reason = self.state.end_reason or "scheduler returned"
            except CharDeadException:
                raise
            except NotInCombatException as exc:
                reason = str(exc)
                outcome = CombatOutcome.SWITCH_TIMEOUT if isinstance(exc, SwitchTimeoutException) else CombatOutcome.ENDED
                self._leave(reason)
                self.task.logger.info(f"combat_once out of combat: {exc}")
            if entered:
                self.combat_end()
            return entered
        except TaskDisabledException:
            outcome, reason = CombatOutcome.TASK_DISABLED, "task disabled"
            self.reset_combat_state(reason)
            raise
        except CharDeadException as exc:
            outcome, reason = CombatOutcome.CHAR_DEAD, str(exc)
            self._leave(reason)
            self.state.reset_team(len(self.chars))
            raise
        except Exception as exc:
            reason = str(exc) or type(exc).__name__
            if entered or not isinstance(exc, WaitFailedException):
                outcome = CombatOutcome.INTERRUPTED
            if entered or self.state.active:
                self.reset_combat_state("combat interrupted")
            raise
        finally:
            duration = max(0.0, self.task.active_time() - started_at) if entered else 0.0
            self.last_result = CombatResult(entered, outcome, reason, duration)

    def combat_end(self) -> None:
        reason = self.state.end_reason or "combat ended"
        current = self.get_current_char()
        try:
            if current is not None:
                current.on_combat_end(self.chars)
        except TaskDisabledException:
            self.chars = []
            reason = "task disabled"
            raise
        finally:
            self._leave(reason)
            self.state.reset_team(len(self.chars))
