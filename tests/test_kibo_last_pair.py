"""残局收尾的测试：只剩 2 张时不该把一局晾在这儿。

线上原样（2026-12-11 00:18）：盘上剩两张一模一样的牌、左右相邻，但左边那张
因为卡面图案偏右 1~2px 只拿到 0.50 分 → 判成 `?` → 排不出对 → 等游戏重排
（游戏不会重排，因为盘上明明还有对）→ 连续 5 帧认不全停手。

这里锁三件事：
1. 只剩 2 张时不管认没认出来，只要位置上连通就直接连；
2. 连不上、或连了 3 次还在，就交回正常判定，不许无限点；
3. 只剩 2 张时不走「未知比例」那道门（1/2 = 50% 必然超线）。
"""

import unittest

from src.tasks.trigger.auto_kibo_pair_task import KiboPairGameplayMixin


class Board:
    def __init__(self, cells):
        self.cells = dict(cells)
        self.count = len(self.cells)
        self.size = (1920, 1080)
        self.cols, self.rows = 10, 8
        self.panel = None
        self.boxes = {
            cell: (60 + cell[0] * 180, 120 + cell[1] * 110, 160, 96) for cell in self.cells
        }


class Task(KiboPairGameplayMixin):
    def __init__(self, config=None):
        self.config = {
            "_末段直连": True,
            "_两击间隔下限(毫秒)": 0,
            "_两击间隔上限(毫秒)": 0,
            "_消除确认时长(秒)": 0.0,
        }
        if config:
            self.config.update(config)
        self.clicks = []
        self.logs = []
        self._kibo_last_tries = 0

    def _can_input(self, hwnd):
        return True

    def _kibo_click(self, hwnd, board, cell):
        self.clicks.append(cell)
        return True

    def _kibo_click_xy(self, hwnd, x, y):
        self.clicks.append((x, y))
        return True

    def log_info(self, message, notify=False):
        self.logs.append(message)

    def info_set(self, key, value):
        pass

    def sleep(self, seconds):
        pass

    def tr(self, text):
        return text


class LastPairTest(unittest.TestCase):
    def test_two_left_clicks_both_even_if_unknown(self):
        task = Task()
        board = Board({(0, 2): -1, (1, 2): 1})
        self.assertTrue(task._kibo_last_pair("hwnd", board))
        self.assertEqual(task.clicks, [(0, 2), (1, 2)])
        self.assertIn("只剩 2 张", task.logs[0])

    def test_two_unknown_left_still_clicks(self):
        """两张都认不出也要点：规则上它们必然同图案。"""
        task = Task()
        board = Board({(0, 2): -1, (1, 2): -1})
        self.assertTrue(task._kibo_last_pair("hwnd", board))
        self.assertEqual(len(task.clicks), 2)

    def test_far_corners_connect_around_outer_ring(self):
        """只剩两张时，盘上空着的地方随便走 —— 对角也能连通（实测坐标会绕外圈）。"""
        task = Task()
        board = Board({(0, 0): 3, (9, 7): 3})
        self.assertTrue(task._kibo_last_pair("hwnd", board))
        self.assertEqual(task.clicks, [(0, 0), (9, 7)])

    def test_gives_up_after_three_tries(self):
        """连了 3 次还在，就别再点了，否则会一直循环到时间上限。"""
        task = Task()
        board = Board({(0, 2): -1, (1, 2): -1})
        self.assertTrue(task._kibo_last_pair("hwnd", board))
        self.assertTrue(task._kibo_last_pair("hwnd", board))
        self.assertTrue(task._kibo_last_pair("hwnd", board))
        self.assertFalse(task._kibo_last_pair("hwnd", board))
        self.assertEqual(len(task.clicks), 6)

    def test_switch_off(self):
        task = Task({"_末段直连": False})
        self.assertFalse(task._kibo_last_pair("hwnd", Board({(0, 2): -1, (1, 2): 1})))
        self.assertEqual(task.clicks, [])

    def test_more_than_two_left_is_not_last_pair(self):
        task = Task()
        board = Board({(0, 2): -1, (1, 2): 1, (2, 2): 1, (3, 2): 1})
        self.assertFalse(task._kibo_last_pair("hwnd", board))
        self.assertEqual(task.clicks, [])


if __name__ == "__main__":
    unittest.main()
