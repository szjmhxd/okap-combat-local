"""重置与节奏的测试。

两条硬规矩，都在这里锁住：

1. 「重置」= 新开一局（整张牌面换新），不是刷新当前盘。所以只有「数目对得上
   却真走不通」才许点；有牌没认出来、或某类剩奇数张时，那个「无解」是假的，
   点了等于把一张能解的盘面扔掉。点之前必须存一张截图，点完必须等新盘面。
2. 点击不再匀速砸：两击之间 250~600ms，对与对之间再歇 180~450ms。
"""

import os
import tempfile
import unittest

import numpy as np

from src.tasks.trigger.auto_kibo_pair_task import KiboPairGameplayMixin


class Board:
    """够用的盘面替身。"""

    def __init__(self, cells, boxes=None):
        self.cells = dict(cells)
        self.count = len(self.cells)
        self.size = (1920, 1080)
        self.panel = None
        self.boxes = boxes or {
            cell: (60 + cell[0] * 180, 120 + cell[1] * 110, 160, 96) for cell in self.cells
        }


class VerdictTest(unittest.TestCase):
    """「排不出对」到底该不该重置。"""

    def verdict(self, cells):
        return KiboPairGameplayMixin._kibo_dead_verdict(Board(cells))

    def test_all_distinct_labels_is_detection_failure(self):
        self.assertEqual(self.verdict({(0, 0): 1, (1, 1): 2, (2, 2): 3}), "no_pair")

    def test_odd_leftover_is_suspicious(self):
        # 图案 2 只剩一张：牌是成对的，这一张一定是被认成了别的图案
        self.assertEqual(self.verdict({(0, 0): 1, (1, 1): 1, (2, 2): 2}), "suspect")

    def test_unknown_card_is_suspicious(self):
        # 有一张没认出来，配对数目就不可信，不能判「真无解」
        self.assertEqual(self.verdict({(0, 0): 1, (1, 1): 1, (2, 2): -1}), "suspect")

    def test_even_counts_is_real_dead_end(self):
        self.assertEqual(
            self.verdict({(0, 0): 1, (1, 1): 1, (2, 2): 2, (3, 3): 2}), "dead_end"
        )

    def test_hint_explains_why(self):
        hint = KiboPairGameplayMixin._kibo_suspect_hint(
            Board({(0, 0): 1, (1, 1): 1, (2, 2): 2, (3, 3): -1})
        )
        self.assertIn("没认出来", hint)
        self.assertIn("剩1张", hint)


class ShotTest(unittest.TestCase):
    """存档截图：原图 + 标注件都要落盘，且不写进会被自动清理的目录。"""

    class Task(KiboPairGameplayMixin):
        def __init__(self, folder):
            self.config = {"_调试截图目录": folder}
            self.logs = []
            self._kibo_parked = None

        def log_info(self, message, notify=False):
            self.logs.append(message)

        def _kibo_park_cursor(self, hwnd, board=None):
            pass

    def test_writes_raw_and_marked(self):
        image = np.zeros((1080, 1920, 3), dtype=np.uint8)
        board = Board({(0, 0): 1, (1, 1): -1})
        with tempfile.TemporaryDirectory() as folder:
            task = self.Task(folder)
            path = task._kibo_shot("dead", board, "hwnd", frame=image)
            self.assertTrue(path and path.endswith("_marked.png"))
            names = sorted(os.listdir(folder))
            self.assertEqual(len(names), 2)
            self.assertTrue(any(name.endswith("_marked.png") for name in names))
            self.assertTrue(any(name.endswith("_dead.png") for name in names))
            self.assertEqual(task.logs, [])

    def test_without_board_only_raw(self):
        image = np.zeros((1080, 1920, 3), dtype=np.uint8)
        with tempfile.TemporaryDirectory() as folder:
            task = self.Task(folder)
            path = task._kibo_shot("reset_after", None, "hwnd", frame=image)
            self.assertTrue(path and path.endswith("_reset_after.png"))
            self.assertEqual(len(os.listdir(folder)), 1)

    def test_missing_frame_is_not_an_error(self):
        with tempfile.TemporaryDirectory() as folder:
            task = self.Task(folder)
            task.next_frame = lambda: None
            self.assertIsNone(task._kibo_shot("x", None, "hwnd"))
            self.assertEqual(task.logs, [])


class ResetTest(unittest.TestCase):
    """「重置」前后各存一张图，点完要等到新盘面；等不到就交回 None。"""

    class Task(KiboPairGameplayMixin):
        def __init__(self, boards, timeout=3.0):
            self.config = {"_重置截图": True, "_重开等待(秒)": timeout}
            self.width, self.height = 1920, 1080
            self.boards = list(boards)
            self.shots = []
            self.clicks = []
            self.logs = []
            self._time = 0.0

        def log_info(self, message, notify=False):
            self.logs.append(message)

        def sleep(self, seconds):
            self._time += max(0.0, seconds)

        def active_time(self):
            return self._time

        def _can_input(self, hwnd):
            return True

        def _kibo_read(self, hwnd=None):
            return self.boards.pop(0) if self.boards else None

        def _kibo_shot(self, tag, board=None, hwnd=None, frame=None):
            self.shots.append(tag)
            return f"<{tag}>"

        def _kibo_click_xy(self, hwnd, x, y):
            self.clicks.append((x, y))

    def test_returns_fresh_board_and_archives_both_sides(self):
        fresh = Board({(0, 0): 1, (1, 0): 1})
        task = self.Task([fresh])
        self.assertIs(task._kibo_reset("hwnd", Board({(0, 0): 1})), fresh)
        self.assertEqual(task.shots, ["reset_before", "reset_after"])
        # 1920x1080 上「重置」在 0.821 / 0.491
        self.assertEqual(task.clicks, [(1576, 530)])
        self.assertTrue(any("新局已开" in line for line in task.logs))

    def test_returns_none_when_new_board_never_shows(self):
        task = self.Task([])
        self.assertIsNone(task._kibo_reset("hwnd"))
        self.assertEqual(task.shots, ["reset_before", "reset_after", "reset_timeout"])

    def test_keeps_polling_until_board_readable(self):
        blank = Board({})
        fresh = Board({(0, 0): 1, (1, 0): 1, (2, 0): 2})
        task = self.Task([blank, fresh])
        self.assertIs(task._kibo_reset("hwnd"), fresh)

    def test_shot_can_be_switched_off(self):
        fresh = Board({(0, 0): 1, (1, 0): 1})
        task = self.Task([fresh])
        task.config["_重置截图"] = False
        task._kibo_reset("hwnd")
        self.assertEqual(task.shots, [])


class PaceTest(unittest.TestCase):
    """两击之间、对与对之间都要有随机延时，别匀速往下砸。"""

    class Task(KiboPairGameplayMixin):
        def __init__(self):
            self.config = {"_校验间隔(对)": 0, "_消除确认时长(秒)": 0.12}
            self._kibo_settle = None
            self._kibo_bg_click = False
            self._kibo_bg_miss = 0
            self._kibo_click_ok = False
            self._time = 0.0
            self.events = []
            self.board = Board({(0, 0): 1, (1, 0): 1, (2, 0): 2, (3, 0): 2})

        def _can_input(self, hwnd):
            return True

        def sleep(self, seconds):
            self._time += max(0.0, seconds)

        def _kibo_draw(self, board, move=None, full=False):
            pass

        def _kibo_log_batch(self, batch, stale, after):
            self.events.append(("log", self._time))

        def _kibo_click(self, hwnd, board, cell):
            self.events.append(("click", cell, self._time))
            return True

        def _kibo_read(self, hwnd=None):
            # 这一批点完就当全消了
            return Board({})

    def test_gaps_are_jittered_and_slow_enough(self):
        task = self.Task()
        plan = [((0, 0), (1, 0), 0), ((2, 0), (3, 0), 0)]
        task._kibo_run_plan("hwnd", task.board, plan, set(), {})

        clicks = [(event[1], event[2]) for event in task.events if event[0] == "click"]
        self.assertEqual(len(clicks), 4)

        # 同一对的两张：250~600ms
        for index in (0, 2):
            gap = clicks[index + 1][1] - clicks[index][1]
            self.assertGreaterEqual(gap, 0.25 - 1e-9)
            self.assertLessEqual(gap, 0.60 + 1e-9)

        # 对与对之间：消除确认 0.12 再加 180~450ms
        gap = clicks[2][1] - clicks[1][1]
        self.assertGreaterEqual(gap, 0.12 + 0.18 - 1e-9)
        self.assertLessEqual(gap, 0.12 + 0.45 + 1e-9)

    def test_no_extra_gap_after_last_pair(self):
        task = self.Task()
        plan = [((0, 0), (1, 0), 0)]
        task._kibo_run_plan("hwnd", task.board, plan, set(), {})
        # 最后一对点完直接复核，不再白等一段对间停顿
        self.assertLess(task._time, 0.60 + 0.12 + 0.36)


if __name__ == "__main__":
    unittest.main()
