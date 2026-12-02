from dataclasses import dataclass, field
from enum import StrEnum

from src.image.combat_hud import BossState, read_boss_state
from src.image.element_marks import ELEMENTS, read_element_marks


class CombatOutcome(StrEnum):
    NOT_ENTERED = "not_entered"
    ENDED = "ended"
    SCHEDULER_RETURNED = "scheduler_returned"
    SWITCH_TIMEOUT = "switch_timeout"
    CHAR_DEAD = "char_dead"
    TASK_DISABLED = "task_disabled"
    INTERRUPTED = "interrupted"


@dataclass(frozen=True)
class CombatResult:
    """最近一次调度尝试的结果。duration 是入战后经过的活跃秒数。"""

    entered: bool
    outcome: CombatOutcome
    reason: str
    duration: float


@dataclass
class SlotState:
    """本场战斗中，该槽位最近的切出、切入、行动开始和完整行动结束时间。"""

    last_switch_time: float = -1.0
    last_switch_in_time: float = -1.0
    last_perform: float = -1.0
    last_perform_end: float = -1.0
    # 技能键 -> 内部冷却结束时刻。按「说明冷却 + 施放占用」推算，避免只靠图标抖动判断。
    skill_cd_until: dict[str, float] = field(default_factory=dict)


@dataclass
class CombatState:
    """一场战斗的共享状态。角色和调度器始终读取 Combat 持有的同一个实例。"""

    active: bool = False
    current_index: int | None = None
    slots: tuple[SlotState, ...] = ()
    started_at: float = 0.0
    end_reason: str = ""
    skip_combat_check: bool = False
    freeze_durations: list[tuple[float, float, float]] = field(default_factory=list)
    element_marks: dict[str, int] = field(default_factory=lambda: dict.fromkeys(ELEMENTS, 0))
    boss: BossState = field(default_factory=BossState)
    # 破盾失衡（BREAK）与狂暴（FURY）的持续窗口。HUD 上的标志会被特效闪断，
    # 用 hold 把整段接起来；实测断口最长约 3s（178.2~181.3）。
    broken_until: float = 0.0
    fury_until: float = 0.0
    BROKEN_HOLD = 3.0
    FURY_HOLD = 2.0
    _previous_marks: dict[str, int] | None = field(default=None, init=False, repr=False, compare=False)

    def read_hud(self, frame, now: float | None = None) -> None:
        marks = read_element_marks(frame)
        # 印记生成、消耗时的光效可短暂遮住相邻球。入战直接取值，之后逐元素确认变化。
        if self._previous_marks is None:
            self.element_marks = marks.copy()
        else:
            for element, count in marks.items():
                if count == self._previous_marks[element]:
                    self.element_marks[element] = count
        self._previous_marks = marks
        self.boss = read_boss_state(frame)
        if now is not None:
            if self.boss.broken:
                self.broken_until = now + self.BROKEN_HOLD
            if self.boss.fury:
                self.fury_until = now + self.FURY_HOLD

    def clear_hud(self) -> None:
        self.element_marks = dict.fromkeys(ELEMENTS, 0)
        self._previous_marks = None
        self.boss = BossState()
        self.broken_until = 0.0
        self.fury_until = 0.0

    def reset_team(self, team_size: int) -> None:
        self.current_index = None
        self.slots = tuple(SlotState() for _ in range(team_size))
        self.started_at = 0.0
        self.freeze_durations.clear()
        self.clear_hud()

    def set_current(self, index: int, now: float) -> None:
        """同一次 HUD 确认同时记录切出和切入。重复看到同一角色时保留原时间。"""
        if not 0 <= index < len(self.slots):
            raise IndexError(f"Invalid team slot: {index}")
        if self.current_index == index:
            return
        if self.current_index is not None:
            self.slots[self.current_index].last_switch_time = now
        self.slots[index].last_switch_in_time = now
        self.current_index = index
