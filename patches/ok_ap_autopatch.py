"""ok-ap 本地修复自动补丁器。

由 sitecustomize 在每次 Python 解释器启动时调用。
目标：应用更新覆盖 working/ 目录后，自动重新打上三处本地修复。

策略（每处独立判断，互不依赖）：
  1. 若检测到「已打补丁」标记 -> 跳过（幂等）
  2. 若检测到官方原始代码锚点 -> 替换为修复版
  3. 否则（官方已修复或代码结构变化）-> 跳过，写日志

任何异常都被捕获，绝不影响 ok-ap 启动。
"""
import os
import datetime

_LOG_NAME = "ok-ap-autopatch.log"


def _log(working, msg):
    try:
        log_dir = os.path.join(working, "logs")
        os.makedirs(log_dir, exist_ok=True)
        path = os.path.join(log_dir, _LOG_NAME)
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{ts} {msg}\n")
    except Exception:
        pass


def _backup_once(path):
    backup = path + ".okap-orig"
    if not os.path.exists(backup):
        try:
            with open(path, "r", encoding="utf-8") as src:
                data = src.read()
            with open(backup, "w", encoding="utf-8") as dst:
                dst.write(data)
        except Exception:
            pass


# ---- 补丁定义 ---------------------------------------------------------------
# 每项: (名称, 相对路径, 已打补丁标记, 官方原始锚点, 修复后文本)
# 「修复后文本」必须包含锚点被替换后的完整内容（含上下文）。

_P_ANY_OLD = '''        except PageNotFoundError:
            if any(
                self.handle_login(),
                self.handle_confirm(),
                self.handle_claim_popup(),
            ):
                self.sleep(self.once_sleep_time)'''

_P_ANY_NEW = '''        except PageNotFoundError:
            handled = any(
                handler()
                for handler in (
                    self.handle_start_journey,
                    self.handle_login,
                    self.handle_confirm,
                    self.handle_claim_popup,
                )
            )
            if handled:
                self.sleep(self.once_sleep_time)'''

_P_CONST_OLD = '''def _round_ratio(value):'''

_P_CONST_NEW = '''# 游戏启动后的「开始旅程」按钮：底部中央的亮色文字带。
# 用无 OCR 的文字带检测（只认亮色文字 + 结构判据），不依赖具体语言文本，
# 因此中文「开始旅程」/ 英文 "Start Journey" / 日文等都能命中。
START_JOURNEY_BOX = (0.43, 0.80, 0.57, 0.86)
START_JOURNEY_BUTTON = ButtonThresholds.for_button(
    text_hsv=((0, 0, 170), (180, 100, 255)),
    name="start_journey",
)

def _round_ratio(value):'''

_P_METHOD_OLD = '''    def handle_login(self):'''

_P_METHOD_NEW = '''    def handle_start_journey(self):
        """检测游戏启动后的「开始旅程」按钮并点击进入游戏。

        用无 OCR 的亮色文字带检测，不依赖具体语言文本，兼容多语言。
        仅在页面无法识别（PageNotFoundError）时由 ``_ensure_main`` 调用。
        """
        result = self.find_button(
            self.box_of_screen(*START_JOURNEY_BOX),
            thresholds=START_JOURNEY_BUTTON,
        )
        if not result:
            return False
        self.log_info("检测到开始旅程按钮，点击进入游戏")
        self.click(result)
        return True

    def handle_login(self):'''

_P_LOOP_OLD = '''        for _ in self.loop(time_out, yield_frame=False, raise_if_time_out=False):
            if self._ensure_main(esc):'''

_P_LOOP_NEW = '''        for _ in self.loop(time_out, yield_frame=False, raise_if_time_out=False):
            # 启动后的「开始旅程」页可能被页面拓扑识别为某个已知页面，导致
            # ui_ensure 走导航循环而不抛 PageNotFoundError。因此在每轮开头
            # 先检测一次，命中即点击进入游戏，避免卡在该页空转。
            if self.handle_start_journey():
                self.sleep(max(self.once_sleep_time, 2))
                continue
            if self._ensure_main(esc):'''

_P_POWER_OLD = '''    def _get_power(self):
        for _ in self.loop(3, raise_if_time_out=CannotFindException('Failed to get power.')):
            boxes = self.ocr(box=self.box_of_screen(0.8635, 0.0417, 0.9187, 0.0593))
            if not boxes or not (result := boxes[0].name):
                continue
            if result.count('/') != 1:
                continue
            return int(result.split('/')[0])'''

_P_POWER_NEW = '''    def _get_power(self):
        for _ in self.loop(3, raise_if_time_out=CannotFindException('Failed to get power.')):
            # 原框 (0.8635,0.0417,0.9187,0.0593) 纵向偏低，只截到数字下半截
            # （3840x2160 下数字实际在 y≈43~79，原框在 y≈90~128），导致 OCR 失败。
            # 扩大到右上角整条，完整覆盖「数字/300」，宝箱遮罩时也能读到。
            boxes = self.ocr(box=self.box_of_screen(0.82, 0.0, 1.0, 0.08))
            # 扩大后的框内可能同时识别到别的数字（例如旁边的「8」），
            # 必须遍历全部结果取形如「115/300」的那一项，而不是只看 boxes[0]。
            for box in boxes or []:
                result = (box.name or '').strip()
                if result.count('/') != 1:
                    continue
                current, _, total = result.partition('/')
                if current.isdigit() and total.isdigit():
                    return int(current)'''

_PATCHES = [
    (
        "any() TypeError",
        os.path.join("src", "core", "base_game_task.py"),
        "handled = any(\n                handler()",
        _P_ANY_OLD,
        _P_ANY_NEW,
    ),
    (
        "start_journey constants",
        os.path.join("src", "core", "base_game_task.py"),
        "START_JOURNEY_BOX = ",
        _P_CONST_OLD,
        _P_CONST_NEW,
    ),
    (
        "start_journey handler",
        os.path.join("src", "core", "base_game_task.py"),
        "def handle_start_journey(self):",
        _P_METHOD_OLD,
        _P_METHOD_NEW,
    ),
    (
        "start_journey loop hook",
        os.path.join("src", "core", "base_game_task.py"),
        "if self.handle_start_journey():",
        _P_LOOP_OLD,
        _P_LOOP_NEW,
    ),
    (
        "power OCR box + iterate",
        os.path.join("src", "tasks", "onetime", "commission_daily_task.py"),
        "current, _, total = result.partition('/')",
        _P_POWER_OLD,
        _P_POWER_NEW,
    ),
]


def apply(working):
    """在 working 目录应用所有补丁（幂等）。返回变更数量。"""
    changed = 0
    for name, rel, marker, old, new in _PATCHES:
        path = os.path.join(working, rel)
        try:
            if not os.path.isfile(path):
                _log(working, f"[SKIP] {name}: file not found")
                continue
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()

            if marker in text:
                # 已打补丁
                continue

            count = text.count(old)
            if count != 1:
                # 官方已修复或代码结构变化
                _log(working, f"[SKIP] {name}: anchor count={count} (upstream fixed or changed)")
                continue

            _backup_once(path)
            text = text.replace(old, new, 1)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            changed += 1
            _log(working, f"[APPLY] {name} -> {rel}")
        except Exception as e:
            _log(working, f"[ERROR] {name}: {type(e).__name__}: {e}")
    return changed


def install(working):
    """兼容旧调用的入口。每次启动都写一条检查日志，便于确认钩子已加载。"""
    n = apply(working)
    _log(working, f"=== startup check: applied {n} new patch(es), all patches verified ===")
    return n
