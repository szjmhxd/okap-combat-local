"""检查「截图前把光标挪出棋盘」这条路径算出的落点是否真的在棋盘外。

用法：
    python tools/check_kibo_park.py            # 用 samples 里的整盘样本
    python tools/check_kibo_park.py a.jpg b.jpg

对每张样本：跑检测器拿到底板外框 → 算棋盘矩形 → 算光标落点，
在图上画出棋盘框与落点，存成 *_park_check.png，并打印像素与比例。
"""

import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from src.image.kibo_pair_detector import KiboPairDetector  # noqa: E402

# 直接借用玩法类里的两个纯函数，保证「验的就是跑的那份」
from src.tasks.trigger.auto_kibo_pair_task import KiboPairGameplayMixin  # noqa: E402

SAMPLES = [
    "kibo_full.jpg",
    "kibo_tail.jpg",
    "kibo_last2.jpg",
]


def check(path):
    frame = cv2.imread(path)
    if frame is None:
        print(f"[跳过] 读不到 {path}")
        return False
    height, width = frame.shape[:2]
    detector = KiboPairDetector()
    board = detector.read(frame)
    if board is None:
        print(f"[失败] {os.path.basename(path)}：识别不出盘面")
        return False

    rect = KiboPairGameplayMixin._kibo_board_rect(board, width, height)
    spot = KiboPairGameplayMixin._kibo_offboard_xy(rect, width, height)
    left, top, right, bottom = rect

    inside = left <= spot[0] <= right and top <= spot[1] <= bottom
    on_screen = 0 <= spot[0] < width and 0 <= spot[1] < height
    ok = (not inside) and on_screen

    # 落点离棋盘边缘还有多远（正数=在外侧）
    margin_x = max(left - spot[0], spot[0] - right)
    margin_y = max(top - spot[1], spot[1] - bottom)

    print(
        f"{'[通过]' if ok else '[失败]'} {os.path.basename(path)} "
        f"帧 {width}x{height}｜底板 {board.panel}｜卡 {board.count} 张\n"
        f"        棋盘框 {tuple(round(v, 1) for v in rect)}\n"
        f"        落点 ({spot[0]:.1f}, {spot[1]:.1f}) = "
        f"({spot[0] / width:.3f}, {spot[1] / height:.3f})\n"
        f"        在棋盘内 {inside}／在窗口内 {on_screen}"
        f"／横向余量 {margin_x:.1f}px 纵向余量 {margin_y:.1f}px"
    )

    canvas = frame.copy()
    cv2.rectangle(
        canvas,
        (int(left), int(top)),
        (int(right), int(bottom)),
        (0, 220, 0),
        2,
    )
    cv2.drawMarker(
        canvas,
        (int(spot[0]), int(spot[1])),
        (0, 0, 255),
        cv2.MARKER_CROSS,
        26,
        2,
    )
    out = os.path.join(
        os.path.dirname(path), f"{os.path.splitext(os.path.basename(path))[0]}_park_check.png"
    )
    cv2.imwrite(out, canvas)
    print(f"        标注图 → {out}")
    return ok


def main():
    args = sys.argv[1:]
    paths = args or [os.path.join(ROOT, "samples", name) for name in SAMPLES]
    bad = 0
    for path in paths:
        if not check(path):
            bad += 1
    print(f"\n合计 {len(paths)} 张，失败 {bad} 张")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
