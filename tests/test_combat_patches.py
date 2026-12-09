"""战斗补丁的最小回归测试（不连游戏，用假 Combat/Task 驱动）。

跑法（合并树，见 tools/run_tests.py）：
    <ok-ap python>/python.exe tools/run_tests.py                  # 全量
    <ok-ap python>/python.exe tools/run_tests.py test_combat_patches

覆盖三处实机问题：
  1. 艾妮丝 E 被切换动画吃掉时，绝不能直接放 R（必须 E 确认成功才算有光印记）。
  2. F 破盾成功后要补一段平 A，而不是只点一下。
  3. HUD 被演出遮住时（update_state 返回 None），平 A 不能卡住不动。
"""
import unittest
from contextlib import contextmanager

from src.char.anais import Anais
from src.char.base_char import BaseChar
from src.combat.base_scheduler import BaseScheduler
from src.combat.combat_state import CombatState, SlotState


class FakeInteraction:
    def mouse_down(self, key="left"):
        pass

    def mouse_up(self, key="left"):
        pass


class FakeTask:
    def __init__(self, step=0.05):
        self.t = 0.0
        self.step = step
        self.sent = []
        self.clicks = 0
        self.logs = []
        self.frame = object()
        self.executor = type("Executor", (), {"interaction": FakeInteraction()})()

    def active_time(self):
        return self.t

    def loop(self, time_out=0.0, raise_if_time_out=False, yield_frame=True):
        # 模拟取帧：每次迭代推进一点时间，直到超时。
        guard = 0
        while guard < 400:
            guard += 1
            self.t += self.step
            if time_out is not None and self.t >= 1e9:
                return
            yield self.frame

    def sleep(self, sec):
        self.t += sec

    def click(self, x=None, y=None, key="left", down_time=0.0, **kw):
        self.clicks += 1
        self.t += down_time
        return True

    def send_key(self, key, down_time=0.0, **kw):
        self.sent.append(key)
        self.t += down_time
        return True

    def log_info(self, msg):
        self.logs.append(msg)

    def log_debug(self, msg):
        pass

    def log_warning(self, msg):
        pass


class FakeCombat:
    """只提供补丁路径用到的接口。"""

    def __init__(self, observed="self", broken_for=3.0):
        self.task = FakeTask()
        self.state = CombatState()
        self.state.active = True
        self.state.current_index = 0
        self.observed = observed
        self.chars = []
        self.slot = SlotState()
        if broken_for:
            self.state.broken_until = self.task.t + broken_for
        self.performed = 0

    # --- BaseChar 依赖 ---
    def update_state(self, frame=None):
        return self.observed if self.observed != "self" else self.chars[0]

    def handle_frame_action(self):
        return False

    def get_current_char(self):
        return self.chars[0] if self.chars else None

    def slot_state(self, char):
        return self.slot

    def record_perform(self, char):
        self.performed += 1

    @contextmanager
    def combo_lock(self):
        yield

    def try_dodge(self):
        return False

    def check_combat(self):
        pass

    def sleep(self, sec, check_combat=True):
        self.task.t += sec

    def enemy_visible(self, frame=None):
        return True

    def in_break_window(self):
        return self.task.t < self.state.broken_until


class ProbeChar(BaseChar):
    """只探行为，不做任何真实输入。"""

    display_name = "探针"

    def __init__(self, combat, index=0):
        super().__init__(combat, index, "probe", 1.0)

    def skill_ready(self, key, frame=None):
        return self._ready

    _ready = True


class TestAnaisEThenR(unittest.TestCase):
    def test_does_not_cast_r_when_e_never_confirmed(self):
        combat = FakeCombat()
        anais = Anais(combat, 0, "Anais", 1.0)
        combat.chars = [anais]
        # 模拟「切人动画吃掉 E」：图标一直是亮的，按键发不出去（技能始终未确认）。
        anais.skill_ready = lambda key, frame=None: True
        marks = combat.state.element_marks
        marks["light"] = 0
        anais.do_perform()
        self.assertNotIn("r", combat.task.sent, "E 未确认时不应该放 R")
        self.assertIn("e", combat.task.sent, "E 至少要尝试发送")

    def test_casts_r_when_e_confirmed(self):
        combat = FakeCombat()
        anais = Anais(combat, 0, "Anais", 1.0)
        combat.chars = [anais]
        calls = {"n": 0}

        def ready(key, frame=None):
            # E 第一次读取就绪（准备发送），之后视为已进冷却；R/Q 恒就绪。
            if key == "e":
                calls["n"] += 1
                return calls["n"] <= 1
            return True

        anais.skill_ready = ready
        combat.state.element_marks["light"] = 0
        anais.do_perform()
        self.assertIn("e", combat.task.sent)
        self.assertIn("r", combat.task.sent, "E 确认后应该放 R")


class TestActionFramesDuringHiddenHud(unittest.TestCase):
    def test_requires_hud_by_default(self):
        combat = FakeCombat(observed=None)
        char = ProbeChar(combat)
        combat.chars = [char]
        frames = list(char.action_frames(0.5))
        self.assertEqual(frames, [], "HUD 不可见时，读图标的动作不应该拿到帧")

    def test_attack_keeps_going_when_hud_hidden(self):
        combat = FakeCombat(observed=None)
        char = ProbeChar(combat)
        combat.chars = [char]
        frames = list(char.action_frames(0.5, require_hud=False))
        self.assertTrue(frames, "平 A 这类不看图标的动作必须在 HUD 被遮住时继续")

    def test_stops_when_switched_to_other_char(self):
        combat = FakeCombat()
        char = ProbeChar(combat)
        other = ProbeChar(combat, 1)
        combat.chars = [char, other]
        combat.observed = other
        self.assertEqual(list(char.action_frames(0.5, require_hud=False)), [])


class TestBreakFollowUp(unittest.TestCase):
    def _scheduler(self, broken_for):
        from src.combat.default_scheduler import DefaultScheduler

        combat = FakeCombat(broken_for=broken_for)
        char = ProbeChar(combat)
        combat.chars = [char]
        taps = []
        char.tap_attack = lambda count=None: taps.append(count) or True
        scheduler = DefaultScheduler(combat)
        return scheduler, taps

    def test_follow_up_taps_full_window(self):
        scheduler, taps = self._scheduler(broken_for=3.0)
        scheduler._break_follow_up()
        self.assertEqual(taps, [scheduler.BREAK_FOLLOW_UP_TAPS])
        self.assertGreater(scheduler.BREAK_FOLLOW_UP_TAPS, 1, "破盾后不能只点一下")

    def test_follow_up_shortens_when_window_almost_gone(self):
        scheduler, taps = self._scheduler(broken_for=0.5)
        scheduler._break_follow_up()
        self.assertEqual(taps, [2])


if __name__ == "__main__":
    unittest.main(verbosity=2)
