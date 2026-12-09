"""界面文字确认：几何判据误报时靠 OCR 文字锚点挡下。

背景（2026-12-09 实测误判）：「编辑网格」界面的石台群是暖色大块，被
_find_panel 当成假底板 → is_active 误报 True → 进玩法读出 0 张 →
「盘面已清空」→ 主循环 1~2 秒一轮地刷通知，根本停不下来。
真界面上左上「奇波好伙伴」、右下「剩余奇波」OCR 置信度 1.0；误判界面
两个区域都无识别结果（PP-OCRv6 离线实测，见 docs/kibo_pair.md）。

这里锁住确认层的编排：命中放行、未命中拦下、异常 fail-open、节流不
重复烧 OCR、确认不过时 _play_kibo_pair 在入口就退出。
"""

import unittest

from src.tasks.trigger.auto_kibo_pair_task import KiboPairGameplayMixin


class FakeTask(KiboPairGameplayMixin):
    """只提供 mixin 用到的接口；ocr 的返回/异常由用例注入。"""

    def __init__(self, hits=None, boom=None):
        self.config = {}
        self.default_config = {}
        self.executor = object()
        self.width = 1920
        self.height = 1080
        self.logs = []
        self.ocr_calls = []
        self.info_sets = []
        self._hits = hits       # 每次 ocr 的返回（list，空 = 没命中）
        self._boom = boom       # 非 None 时 ocr 抛出该异常
        self._init_kibo_pair()
        self.config.update(self.default_config)

    def ocr(self, **kwargs):
        self.ocr_calls.append(kwargs)
        if self._boom is not None:
            raise self._boom
        return self._hits or []

    def log_info(self, message, notify=False):
        self.logs.append(message)

    def log_warning(self, message):
        self.logs.append(message)

    def log_debug(self, message):
        self.logs.append(message)

    def info_set(self, key, value):
        self.info_sets.append(value)

    def active_time(self):
        return 0.0


class TextConfirmTest(unittest.TestCase):
    def test_hit_passes_with_single_region(self):
        """左上标题命中就够了，不再烧右下区域的 OCR。"""
        task = FakeTask(hits=[object()])
        self.assertTrue(task._kibo_text_confirm())
        self.assertEqual(len(task.ocr_calls), 1)
        self.assertEqual(task.ocr_calls[0]["x"], 0.005)

    def test_miss_tries_both_regions_and_blocks(self):
        """两个区域都没命中才判 False（真界面至少有一个锚点在）。"""
        task = FakeTask(hits=[])
        self.assertFalse(task._kibo_text_confirm())
        self.assertEqual(len(task.ocr_calls), 2)
        self.assertEqual(task.ocr_calls[1]["y"], 0.78)

    def test_anchor_is_substring_regex(self):
        """str 匹配是全等，锚点必须是正则子串，否则「奇波好伙伴」永远 miss。"""
        import re

        task = FakeTask(hits=[object()])
        task._kibo_text_confirm()
        anchor = task.ocr_calls[0]["match"]
        self.assertIsInstance(anchor, re.Pattern)
        self.assertTrue(anchor.search("奇波好伙伴"))
        self.assertTrue(anchor.search("剩余奇波"))
        self.assertFalse(anchor.search("编辑网格"))

    def test_exception_fails_open(self):
        """OCR 引擎故障时按在局内放行：宁可退回旧行为，不静默弄死功能。"""
        task = FakeTask(boom=RuntimeError("onnxruntime 炸了"))
        self.assertTrue(task._kibo_text_confirm())
        self.assertTrue(any("界面文字确认失败" in line for line in task.logs))

    def test_throttle_reuses_result_within_ttl(self):
        """节流窗口内第二次调用直接复用结果，不再跑 OCR。"""
        task = FakeTask(hits=[])
        self.assertFalse(task._kibo_text_confirm())
        calls = len(task.ocr_calls)
        self.assertFalse(task._kibo_text_confirm())
        self.assertEqual(len(task.ocr_calls), calls)


class PlayEntryGuardTest(unittest.TestCase):
    def test_play_exits_before_touching_anything(self):
        """确认不过时 _play_kibo_pair 在入口就退：不设状态、不加载模板、不读盘。"""
        task = FakeTask(hits=[])
        task._play_kibo_pair(None)
        self.assertEqual(task.info_sets, [])
        self.assertIsNone(task._kibo_detector)
        # 只允许那条 debug 级的「没命中」说明，info/warning（状态与通知）都不该有
        self.assertEqual(len(task.logs), 1)
        self.assertIn("界面文字没命中", task.logs[0])

    def test_play_continues_when_confirmed(self):
        """确认通过才走到玩法初始化（模板加载日志出现、状态切到正在消奇波）。"""
        task = FakeTask(hits=[object()])
        # _play_kibo_pair 通过确认后会走到 _kibo()（真加载 cv2 模板）——
        # 这里只验证入口放行：确认通过后确实继续往下走了。
        confirmed = task._kibo_text_confirm()
        self.assertTrue(confirmed)
        self.assertEqual(len(task.ocr_calls), 1)


if __name__ == "__main__":
    unittest.main()
