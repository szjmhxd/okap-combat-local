"""光标挪开的测试：截图前必须先把鼠标移出棋盘，且落点不能落回棋盘里。

鼠标停在哪张牌上，游戏就把那张牌的底色换成淡青高亮、图案跟着偏色，
模板分数会掉到认不出的程度——表现就是「中间那张一直不点」。
所以每帧截图前都要把光标挪到棋盘外，这里锁住落点的几何计算：
棋盘居中走左侧／右侧空白带，棋盘占满整屏才退回左上角。
"""

import unittest

from src.tasks.trigger.auto_kibo_pair_task import KiboPairGameplayMixin

WIDTH, HEIGHT = 1920, 1080


class FakeBoard:
    """只需要 panel 与 size 两个字段，够算棋盘外框。"""

    def __init__(self, panel, size=(1920, 1080)):
        self.panel = panel
        self.size = size
        self.cells = {}
        self.count = 0


def rect_of(board, width=WIDTH, height=HEIGHT):
    return KiboPairGameplayMixin._kibo_board_rect(board, width, height)


def spot_of(rect, width=WIDTH, height=HEIGHT):
    return KiboPairGameplayMixin._kibo_offboard_xy(rect, width, height)


class BoardRectTest(unittest.TestCase):
    def test_uses_panel_with_padding(self):
        # 现在实测的整盘：底板 493,150 起，934x792
        rect = rect_of(FakeBoard((493.0, 150.0, 934.0, 792.0)))
        left, top, right, bottom = rect
        self.assertAlmostEqual(left, 493.0 - 0.015 * WIDTH, places=3)
        self.assertAlmostEqual(top, 150.0 - 0.015 * HEIGHT, places=3)
        self.assertAlmostEqual(right, 493.0 + 934.0 + 0.015 * WIDTH, places=3)
        self.assertAlmostEqual(bottom, 150.0 + 792.0 + 0.015 * HEIGHT, places=3)

    def test_scales_with_frame_size(self):
        """画面被缩放（帧不是 1920 宽）时，框要按客户区比例跟着缩。"""
        board = FakeBoard((960.0, 540.0, 1920.0, 1080.0), size=(3840, 2160))
        rect = rect_of(board)
        left, top, right, bottom = rect
        self.assertAlmostEqual(left, 480.0 - 0.015 * WIDTH, places=3)
        self.assertAlmostEqual(right, 1440.0 + 0.015 * WIDTH, places=3)

    def test_falls_back_without_panel(self):
        rect = rect_of(FakeBoard(None))
        self.assertEqual(rect, (0.24 * WIDTH, 0.10 * HEIGHT, 0.76 * WIDTH, 0.90 * HEIGHT))

    def test_falls_back_without_board(self):
        rect = rect_of(None)
        self.assertEqual(rect, (0.24 * WIDTH, 0.10 * HEIGHT, 0.76 * WIDTH, 0.90 * HEIGHT))


class OffboardPointTest(unittest.TestCase):
    def assert_outside(self, rect, spot):
        left, top, right, bottom = rect
        self.assertFalse(
            left <= spot[0] <= right and top <= spot[1] <= bottom,
            f"落点 {spot} 还在棋盘 {rect} 里",
        )
        self.assertTrue(0 <= spot[0] < WIDTH and 0 <= spot[1] < HEIGHT, f"落点 {spot} 出窗口了")

    def test_picks_left_band_when_room(self):
        rect = (464.2, 133.8, 1455.8, 958.2)
        spot = spot_of(rect)
        self.assert_outside(rect, spot)
        self.assertLess(spot[0], rect[0])                     # 在左侧
        self.assertAlmostEqual(spot[1], (rect[1] + rect[3]) / 2, places=3)  # 竖直居中

    def test_switches_to_right_band_when_board_hugs_left(self):
        rect = (20.0, 133.8, 1455.8, 958.2)
        spot = spot_of(rect)
        self.assert_outside(rect, spot)
        self.assertGreater(spot[0], rect[2])

    def test_falls_back_to_corner_when_board_fills_screen(self):
        rect = (0.0, 0.0, WIDTH, HEIGHT)
        spot = spot_of(rect)
        self.assertLess(spot[0], 0.05 * WIDTH)
        self.assertLess(spot[1], 0.06 * HEIGHT)

    def test_real_sample_stays_outside(self):
        """整盘、8 张残局、最后 2 张这三种盘面实测得到的底板都要落在框外。"""
        panels = [
            (493.0, 150.0, 934.0, 792.0),   # kibo_full：52 张
            (493.0, 152.0, 934.0, 790.0),   # kibo_tail：8 张
            (493.0, 129.0, 934.0, 813.0),   # kibo_last2：2 张
        ]
        for panel in panels:
            rect = rect_of(FakeBoard(panel))
            self.assert_outside(rect, spot_of(rect))


class ReadBeforeCaptureTest(unittest.TestCase):
    """每帧截图前都要挪一次光标，顺序不能反。"""

    class Recorder(KiboPairGameplayMixin):
        def __init__(self):
            self.config = {"_移开鼠标": True}
            self.events = []
            self._kibo_board = None

        def _kibo_park_cursor(self, hwnd, board=None):
            self.events.append(("park", hwnd))

        def next_frame(self):
            self.events.append(("capture", None))
            return None

        def _kibo(self):
            raise AssertionError("读不到帧就不该走到识别")

    def test_park_runs_before_every_capture(self):
        task = self.Recorder()
        self.assertIsNone(task._kibo_read("hwnd"))
        self.assertEqual(task.events, [("park", "hwnd"), ("capture", None)])

    def test_park_can_be_switched_off(self):
        """关掉开关后连 win32 都不该碰，更不该 sleep。"""

        class Stub(KiboPairGameplayMixin):
            def __init__(self):
                self.config = {"_移开鼠标": False}
                self.width, self.height = WIDTH, HEIGHT
                self.logs = []
                self._kibo_parked = None

            def log_info(self, message, notify=False):
                self.logs.append(message)

            def sleep(self, seconds):
                raise AssertionError("关掉之后不该睡")

        task = Stub()
        task._kibo_park_cursor("hwnd")
        self.assertEqual(task.logs, [])
        self.assertIsNone(task._kibo_parked)

        # hwnd 缺失时同样直接返回，不报错
        task.config["_移开鼠标"] = True
        task._kibo_park_cursor(None)
        self.assertEqual(task.logs, [])


class UnknownRetryTest(unittest.TestCase):
    """读到未知格时多截一帧：单帧漏一格，那张牌就整局都不会被点。"""

    class Counted:
        def __init__(self, cells):
            self.cells = cells
            self.count = len(cells)

    class Reader(KiboPairGameplayMixin):
        def __init__(self, frames, retries=1):
            self.config = {"_未知重读次数": retries}
            self.frames = list(frames)
            self.captures = 0
            self._kibo_board = None

        def _kibo_park_cursor(self, hwnd, board=None):
            pass

        def next_frame(self):
            self.captures += 1
            return self.frames.pop(0) if self.frames else None

        def sleep(self, seconds):
            self.slept = getattr(self, "slept", 0.0) + seconds

        def _kibo(self):
            return self          # 帧本身就是预置的盘面，read 直接返回

        def read(self, frame):
            return None if frame == "blank" else frame

    def test_keeps_second_frame_when_fewer_unknowns(self):
        first = self.Counted({(0, 0): 1, (1, 0): -1})
        second = self.Counted({(0, 0): 1, (1, 0): 3})
        task = self.Reader([first, second])
        self.assertIs(task._kibo_read("hwnd"), second)
        self.assertEqual(task.captures, 2)

    def test_ignores_second_frame_when_not_better(self):
        first = self.Counted({(0, 0): 1, (1, 0): -1})
        task = self.Reader([first, self.Counted({(0, 0): 1, (1, 0): -1})])
        self.assertIs(task._kibo_read("hwnd"), first)
        self.assertEqual(task.captures, 2)

    def test_does_not_recapture_when_all_recognised(self):
        """全认对就别多截：这直接决定一局要几帧。"""
        clean = self.Counted({(0, 0): 1, (1, 0): 3})
        task = self.Reader([clean, self.Counted({})])
        self.assertIs(task._kibo_read("hwnd"), clean)
        self.assertEqual(task.captures, 1)

    def test_retry_can_be_disabled(self):
        dirty = self.Counted({(0, 0): -1})
        task = self.Reader([dirty, self.Counted({})], retries=0)
        self.assertIs(task._kibo_read("hwnd"), dirty)
        self.assertEqual(task.captures, 1)

    def test_empty_board_stops_after_one_frame(self):
        empty = self.Counted({})
        task = self.Reader([empty, self.Counted({})])
        self.assertIs(task._kibo_read("hwnd"), empty)
        self.assertEqual(task.captures, 1)

    def test_survives_a_frame_without_panel(self):
        """动画期有一帧连底板都没找到，不该就此判定「已退出玩法」。"""
        good = self.Counted({(0, 0): 1, (1, 0): 1})
        task = self.Reader(["blank", good])
        self.assertIs(task._kibo_read("hwnd"), good)
        self.assertEqual(task.captures, 2)

    def test_gives_up_only_after_all_attempts(self):
        task = self.Reader(["blank", "blank", "blank", "blank"], retries=3)
        self.assertIsNone(task._kibo_read("hwnd"))
        self.assertEqual(task.captures, 4)


if __name__ == "__main__":
    unittest.main()
