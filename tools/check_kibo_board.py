"""离线验算：拿一张「奇波好伙伴」截图跑检测 + 求解，输出盘面、候选对和标注图。

    python tools/check_kibo_board.py <截图.png> [输出标注图.png]

不需要打开游戏、不发送任何输入，用来确认模板库与求解器是否正确。
"""

import sys
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.image.kibo_pair_detector import KiboPairDetector   # noqa: E402
from src.image.kibo_pair_solver import (                    # noqa: E402
    find_moves,
    grid_bounds,
    pairable_types,
    type_counts,
)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    shot = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else "kibo_board_check.png"

    frame = cv2.imread(shot)
    detector = KiboPairDetector()
    print(f"[模板] {len(detector.templates)} 组：{detector.groups}")

    board = detector.read(frame)
    if board is None:
        print("[FAIL] 没识别出牌阵")
        return 1

    print(f"[盘面] {board.cols} 列 × {board.rows} 行，共 {board.count} 张，"
          f"步距 {board.pitch[0]:.1f}×{board.pitch[1]:.1f}")

    grid = [["." for _ in range(board.cols)] for _ in range(board.rows)]
    for (col, row), label in board.cells.items():
        grid[row][col] = ("?" if label < 0 else f"{label:X}")
    print("[布局]（? = 识别不确定）")
    for line in grid:
        print("  " + " ".join(line))

    unknown = [cell for cell, label in board.cells.items() if label < 0]
    counts = type_counts(board.cells)
    print(f"[统计] 可配对种类 {pairable_types(board.cells)}，"
          f"各类张数 {sorted(counts.items())}，不确定 {len(unknown)} 张")
    for cell in unknown:
        print(f"  ? {cell} 最高相似度 {board.scores.get(cell, 0):.3f}"
              f"（阈值 {detector.threshold} / 领先 {detector.margin}）")

    bounds = grid_bounds(board.cols, board.rows, 1)
    moves = find_moves(board.cells, bounds)
    print(f"[求解] 可连对 {len(moves)} 个，前 8 个：")
    for a, b, turns in moves[:8]:
        print(f"  {a} ↔ {b}  {turns} 折  ({board.cells[a]:X} / {board.cells[b]:X})")

    if moves:
        a, b, _ = moves[0]
        for cell, color in ((a, (0, 0, 255)), (b, (0, 0, 255))):
            x, y, w, h = board.boxes[cell]
            cv2.rectangle(frame, (x, y), (x + w, y + h), color, 3)
    for cell, label in board.cells.items():
        x, y, w, h = board.boxes[cell]
        cv2.rectangle(frame, (x, y), (x + w, y + h), (0, 200, 0), 1)
        text = "?" if label < 0 else f"{label}"
        cv2.putText(frame, text, (x + 4, y + 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                    (0, 0, 255) if label < 0 else (255, 0, 0), 1, cv2.LINE_AA)
    cv2.imwrite(out, frame)
    print(f"[输出] 标注图 -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
