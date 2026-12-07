"""点击通道测试：后台点击要「不动系统光标」，且失败时能干净降级。

原来走的是框架的 click_at → run_at_window_pos：移动光标、睡 0.5s、点、
再睡 0.5s、把光标还原。一次点击 1 秒起，26 对光这一项就 50 多秒，
光标还每次弹回原处（看着像「点了又不点」）。
现在改成直接往窗口投 WM_LBUTTONDOWN/UP，这个测试锁住消息格式与降级路径。
"""

import unittest

from src.tasks.trigger.auto_kibo_pair_task import KiboPairGameplayMixin


class FakeInteraction:
    def __init__(self):
        self.calls = []
        self.activated = 0

    def try_activate(self):
        self.activated += 1

    def post(self, message, wparam, lparam):
        self.calls.append((message, wparam, lparam))


class FakeExecutor:
    def __init__(self, interaction):
        self.interaction = interaction

    def nullable_frame(self):
        return None


class FakeTask(KiboPairGameplayMixin):
    def __init__(self, interaction=None):
        self.config = {}
        self.default_config = {}
        self.executor = FakeExecutor(interaction) if interaction is not None else object()
        self.width = 1920
        self.height = 1080
        self.fallback = []
        self.logs = []
        self._init_kibo_pair()
        self.config.update(self.default_config)

    def click_at(self, x, y, *args, **kwargs):
        self.fallback.append((x, y))

    def _kibo_fast_click(self, hwnd, x, y):
        """测试里绝不能真动系统光标，只记录。"""
        self.fallback.append((x, y))

    def log_info(self, message, notify=False):
        self.logs.append(message)


class FastClickTest(unittest.TestCase):
    def test_post_messages_without_touching_cursor(self):
        interaction = FakeInteraction()
        task = FakeTask(interaction)
        task._kibo_bg_click = True          # 显式开后台点击
        task._kibo_click_xy(None, 640, 360)

        import win32con

        self.assertEqual(task.fallback, [])
        self.assertEqual(interaction.activated, 1)
        self.assertEqual([call[0] for call in interaction.calls],
                         [win32con.WM_LBUTTONDOWN, win32con.WM_LBUTTONUP])
        self.assertEqual(interaction.calls[0][1], win32con.MK_LBUTTON)
        self.assertEqual(interaction.calls[1][1], 0)
        # lParam 低字是 x、高字是 y（客户区坐标）
        down = interaction.calls[0][2]
        self.assertEqual((down & 0xFFFF, down >> 16), (640, 360))

    def test_defaults_to_fast_native_click(self):
        """默认关后台投放（实测游戏不认），走原生鼠标快路径。"""
        interaction = FakeInteraction()
        task = FakeTask(interaction)
        task._kibo_click_xy(None, 10, 20)
        self.assertEqual(task.fallback, [(10, 20)])
        self.assertEqual(interaction.calls, [])

    def test_falls_back_to_native_when_bg_disabled(self):
        task = FakeTask(FakeInteraction())
        task._kibo_bg_click = False
        task._kibo_click_xy(None, 10, 20)
        self.assertEqual(task.fallback, [(10, 20)])

    def test_falls_back_to_native_when_post_missing(self):
        task = FakeTask(None)      # executor 没有 interaction
        task._kibo_bg_click = True
        task._kibo_click_xy(None, 11, 21)
        self.assertEqual(task.fallback, [(11, 21)])

    def test_falls_back_to_native_when_post_raises(self):
        class Boom(FakeInteraction):
            def post(self, *args):
                raise OSError("窗口没了")

        task = FakeTask(Boom())
        task._kibo_bg_click = True
        task._kibo_click_xy(None, 12, 22)
        self.assertEqual(task.fallback, [(12, 22)])
        # 单次异常不该就地「永久降级」：降级只由连续多批没消来判定，
        # 否则一局误判就会把配置写死，之后每局都慢两秒。
        self.assertTrue(task._kibo_bg_click)
        self.assertIn("后台点击不可用", task.logs[-1])


if __name__ == "__main__":
    unittest.main()
