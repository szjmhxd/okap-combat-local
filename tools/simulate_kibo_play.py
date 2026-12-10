"""回路测试：用一张静态截图当「假游戏」，跑完整局自动消除。

    python tools/simulate_kibo_play.py <截图.png> [--no-outer]

    --no-outer 关闭「绕外圈」规则，用来制造死局、验证重置分支。

假游戏的行为：
  点第一张 → 选中；点第二张 → 若图案相同且可连（和游戏同规则）就擦掉这两张；
  点不同图案 → 只换选中（与游戏一致，无惩罚）；点「重置」→ 全盘恢复重开。

不做任何真实输入，只验证「检测 → 求解 → 点击 → 复核 → 重开」这条链路。
"""

import random
import sys
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.image.kibo_pair_detector import KiboPairDetector       # noqa: E402
from src.image.kibo_pair_solver import connect_turns, grid_bounds, outer_bounds  # noqa: E402
from src.tasks.trigger.auto_kibo_pair_task import KiboPairGameplayMixin  # noqa: E402


class FakeBox:
    def __init__(self, x1, y1, x2, y2):
        self.box = (x1, y1, x2, y2)


class FakeExecutor:
    def __init__(self, world):
        self.world = world

    def nullable_frame(self):
        return self.world.frame()


class FakeTask(KiboPairGameplayMixin):
    """只实现任务层用到的那几个方法，其余交给 mixin 自己。"""

    def __init__(self, world):
        self.world = world
        self.config = dict(world.defaults)
        self.default_config = {}
        self.logger = None
        self.width = world.width
        self.height = world.height
        self.executor = FakeExecutor(world)
        self._stalled_frame = None
        self._kibo_detector = None
        self._kibo_board = None
        self._time = 0.0
        self._logs = []
        self.resets = 0
        self.shots = []
        self.clicks = 0
        self.frames = 0
        self._init_kibo_pair()
        self.config.update(world.defaults)

    # ── 框架替身 ──
    def tr(self, text):
        return text

    def log_info(self, message, notify=False):
        self._logs.append(message)
        print(f"  [{self._time:6.1f}s] {message}")

    def log_warning(self, message, notify=False):
        # 框架里 warn 和 info 分开记；模拟器只关心时序，合并打印即可
        self.log_info(message, notify)

    def info_set(self, key, value):
        pass

    def active_time(self):
        return self._time

    def sleep(self, seconds):
        self._time += max(0.0, seconds)

    def next_frame(self):
        self.frames += 1
        self._time += 0.03
        return self.world.frame()

    def _can_input(self, hwnd):
        return True

    def _kibo_park_cursor(self, hwnd, board=None):
        """模拟器里没有真实光标，也没有悬停高亮，挪光标这一步直接跳过。"""
        pass

    def _kibo_restore_cursor(self, hwnd):
        pass

    def _kibo_shot(self, tag, board=None, hwnd=None, frame=None):
        """模拟器不落盘，只记一笔，避免把真实截图目录写脏。"""
        self.shots.append(tag)
        return f"<sim:{tag}>"

    def click_at(self, x, y, *args, **kwargs):
        self.clicks += 1
        self.world.click(x, y, self)

    def _kibo_fast_click(self, hwnd, x, y):
        """生产环境这里是 SetCursorPos + mouse_event 的原生点击，模拟器换成假点击。"""
        self.click_at(x, y)

    def box_of_screen(self, x=0, y=0, to_x=1.0, to_y=1.0, name=None, **kwargs):
        return FakeBox(x * self.width, y * self.height, to_x * self.width, to_y * self.height)

    def draw_boxes(self, name, boxes, color=None):
        pass


class World:
    """用截图模拟一局：擦掉的牌直接涂成底板色。"""

    def __init__(self, image, detector):
        self.image = image
        self.detector = detector
        self.height, self.width = image.shape[:2]
        board = detector.read(image)
        if board is None:
            raise SystemExit("[FAIL] 截图里没识别出牌阵")
        self.board = board
        self.labels = dict(board.cells)
        self.present = set(board.cells)
        self.selected = None
        self.canvas = image.copy()
        # 默认值与生产配置一致，这样模拟出来的节奏就是真机节奏
        self.defaults = {
            "_两击间隔下限(毫秒)": 250,
            "_两击间隔上限(毫秒)": 600,
            "_对间停顿下限(毫秒)": 180,
            "_对间停顿上限(毫秒)": 450,
            "_消除确认时长(秒)": 0.12,
            "_校验间隔(对)": 5,
            "_一次规划上限(对)": 0,
            "_后台点击": False,
            "_点击按下时长(毫秒)": 8,
            "_鼠标移动等待(毫秒)": 25,
            "_降级确认批次": 2,
            "_识别阈值": 0.55,
            "_识别领先幅度": 0.04,
            "_同型模板合并阈值": 0.30,
            "_最大重置次数": 5,
            "_重置截图": False,
            "_重开等待(秒)": 10.0,
            "_奇波时长上限(秒)": 300.0,
            "_移开鼠标": True,
            "_移开鼠标等待(毫秒)": 150,
            "_未知重读次数": 3,
            "_未知重读间隔(秒)": 0.15,
            "_未知容忍比例": 0.35,
            "_允许绕外圈": True,
            "_重置按钮X": 0.821,
            "_重置按钮Y": 0.491,
            "画调试框": False,
        }
        self.board_color = tuple(int(v) for v in image[200, 560])

    def _erase(self, cell):
        x, y, w, h = self.board.boxes[cell]
        self.canvas[y:y + h, x:x + w] = self.board_color

    def _restore(self):
        self.canvas = self.image.copy()

    def frame(self):
        return self.canvas

    def click(self, x, y, task):
        # 先看是不是点了重置
        reset_x = self.width * self.defaults["_重置按钮X"]
        reset_y = self.height * self.defaults["_重置按钮Y"]
        if abs(x - reset_x) < 60 and abs(y - reset_y) < 40:
            task.resets += 1
            self.present = set(self.labels)
            self.selected = None
            self._restore()
            print("  [游戏] 收到重置：全盘恢复")
            return

        cell = None
        for candidate in self.present:
            bx, by, bw, bh = self.board.boxes[candidate]
            if bx <= x <= bx + bw and by <= y <= by + bh:
                cell = candidate
                break
        if cell is None:
            print(f"  [游戏] 点空了 ({x},{y})")
            return
        if self.selected is None:
            self.selected = cell
            return
        if self.selected == cell:
            self.selected = None
            return

        first, second = self.selected, cell
        cells = {pos: self.labels[pos] for pos in self.present}
        bounds = grid_bounds(self.board.cols, self.board.rows, 1)
        turns = connect_turns(cells, first, second, bounds)
        if turns is None:
            # 与游戏一致：点不同图案只是换选中，不算失败
            self.selected = cell
            return
        self.present.discard(first)
        self.present.discard(second)
        self._erase(first)
        self._erase(second)
        self.selected = None


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    image = cv2.imread(sys.argv[1])
    if image is None:
        print("[FAIL] 读不到截图")
        return 1
    random.seed(7)

    detector = KiboPairDetector()
    world = World(image, detector)
    if "--no-outer" in sys.argv:
        world.defaults["_允许绕外圈"] = False
    task = FakeTask(world)
    print(f"[开始] 盘面 {world.board.count} 张 / {world.board.cols}×{world.board.rows}，"
          f"图案组 {len(detector.templates)} 张模板 / {len(detector.groups)} 类")

    task._play_kibo_pair(object())

    remaining = len(world.present)
    print(f"[结果] 剩余 {remaining} 张，点击 {task.clicks} 次，截图 {task.frames} 帧，"
          f"重置 {task.resets} 次，模拟用时 {task._time:.1f}s")
    return 0 if remaining == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
