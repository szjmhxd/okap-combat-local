"""量一下奇波好伙伴的识别与规划耗时，用来核对 docs/kibo_pair.md 里的数字。

    PYTHONPATH=. python tools/bench_kibo.py
    PYTHONPATH=. python tools/bench_kibo.py samples/kibo_tail.jpg

只读本地截图，不玩游戏、不动鼠标。默认跑 samples/kibo_full.jpg（满盘 52 张）。
"""

import ctypes
import statistics
import sys
import time
from ctypes import wintypes
from pathlib import Path

import cv2

from src.image.kibo_pair_detector import KiboPairDetector
from src.image.kibo_pair_solver import grid_bounds, plan_all

DEFAULT_SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "kibo_full.jpg"
# 用于看分辨率对耗时的影响：等比放大到这些宽度
SIZES = [(1920, 1080), (2560, 1440), (2880, 1620)]
ROUNDS = 5


class _PMC(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def working_set_mb():
    """当前进程的常驻/峰值内存（MB）；非 Windows 或调用失败就返回 None。"""
    try:
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PMC), wintypes.DWORD]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        counter = _PMC()
        counter.cb = ctypes.sizeof(_PMC)
        if not psapi.GetProcessMemoryInfo(
                kernel32.GetCurrentProcess(), ctypes.byref(counter), counter.cb):
            return None
        return counter.WorkingSetSize / 2 ** 20, counter.PeakWorkingSetSize / 2 ** 20
    except Exception:
        return None


def main():
    sample = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_SAMPLE
    image = cv2.imread(str(sample))
    if image is None:
        print(f"[FAIL] 读不到 {sample}")
        return 1

    before = working_set_mb()
    started = time.perf_counter()
    detector = KiboPairDetector()
    load_ms = (time.perf_counter() - started) * 1000
    print(f"模板加载+合并 : {load_ms:7.1f} ms（{len(detector.templates)} 张模板 / "
          f"{len(detector.groups)} 类，每进程一次）")

    for width, height in SIZES:
        frame = image if image.shape[1] == width else cv2.resize(image, (width, height))
        board = detector.read(frame)
        if board is None:
            print(f"{width}x{height}: 没识别出牌阵，跳过")
            continue
        times, plans = [], []
        for _ in range(ROUNDS):
            start = time.perf_counter()
            board = detector.read(frame)
            times.append((time.perf_counter() - start) * 1000)
            start = time.perf_counter()
            plan, _ = plan_all(board.cells, grid_bounds(board.cols, board.rows, 1))
            plans.append((time.perf_counter() - start) * 1000)
        memory = working_set_mb()
        extra = ""
        if memory:
            extra = f" | 进程 {memory[0]:5.1f} MB / 峰值 {memory[1]:5.1f} MB"
        print(f"{width}x{height}: 识别 中位 {statistics.median(times):6.1f} ms / 最慢 {max(times):6.1f} ms"
              f" | 规划 {statistics.median(plans):6.1f} ms（{board.count} 张 / {len(plan)} 对）{extra}")

    if before:
        print(f"（启动基线 {before[0]:.1f} MB，本脚本不含 ok-ap 自身的框架开销）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
