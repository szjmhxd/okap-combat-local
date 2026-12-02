"""敌方强力攻击的十字闪光提示（黄光格挡 / 红闪闪避）。

实战采样确认：提示是一横一竖两条**细亮线**，横线常被角色与特效打断、只覆盖中间
一段，竖线却几乎贯穿全高。所以主判据放在竖线上（覆盖率 + 线宽），横线只作为
「确实有横向亮痕」的辅助条件，不再要求两条线都铺满。

分辨率很关键：4K 原图上的提示线只有 2~3 px，直接缩到 640 宽会被插值抹平，实测
竖线覆盖率从 0.95 掉到 0.4 以下，这也是之前「几乎从不触发」的直接原因。这里统一
缩到 1920 宽再判断，线宽仍有 1~2 px。

颜色只用来区分动作：黄光走格挡、红闪走闪避，其它暖色（火焰、火系技能）颜色分布
散、竖线窄，会被线宽判据挡掉。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from math import inf
from pathlib import Path

import cv2
import numpy as np
from ok import Logger

from src.image.team_portraits import valid_frame

_logger = Logger.get_logger(__name__)

FLASH_RED = "red"
FLASH_YELLOW = "yellow"

# 判定用的工作宽度。4K 缩一半、1080p 原样，线宽都还在 1px 以上。
_WORK_WIDTH = 1920
# UI 保护区（比例）：顶部状态栏/血条、底部技能栏、左右装饰边框。
_UI_TOP = 0.10
_UI_BOTTOM = 0.88
_UI_LEFT = 0.035
_UI_RIGHT = 0.965
# 连接断口的横向/纵向闭运算长度（工作宽度下的像素）。
_CLOSE_LEN = 25
# 红线跨 0°（170~180 与 0~10 连续），折叠后取中位数区分红黄。
_HUE_SPLIT = 15.0


@dataclass(frozen=True)
class FlashFeatures:
    """一帧的闪光特征。col 是竖线覆盖率，row 是横线覆盖率，width 是竖线像素宽。

    ``core`` 是交点附近 120×120 范围内的暖色像素占全部暖色的比例：真正的提示线是
    均匀的两条细线，``core`` 很小；暴击星光/爆炸的亮核集中在交点，``core`` 会到 0.26。
    """

    col_spread: float
    row_spread: float
    col_width: int
    hue: float
    row: int
    col: int
    area: float
    core: float = 0.0
    frame_time: float = 0.0

    @property
    def kind(self) -> str:
        return FLASH_RED if self.hue < _HUE_SPLIT else FLASH_YELLOW

    def describe(self) -> str:
        return (f"kind={self.kind} col={self.col_spread:.3f} row={self.row_spread:.3f} "
                f"width={self.col_width} hue={self.hue:.0f} area={self.area:.3f} "
                f"core={self.core:.2f} at=({self.col},{self.row})")


def _warm_mask(frame: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """返回（暖色掩膜，色相图）。掩膜已遮掉固定 UI。

    用 ``cv2.inRange`` 而不是 numpy 布尔运算：后者要对三个通道各做一次 int16
    转换，4K 帧上光这一项就 20 ms 以上。
    """
    height, width = frame.shape[:2]
    scale = min(1.0, _WORK_WIDTH / width)
    if scale < 1.0:
        frame = cv2.resize(frame[:, :, :3], (_WORK_WIDTH, max(1, round(height * scale))),
                           interpolation=cv2.INTER_LINEAR)
    hsv = cv2.cvtColor(frame[:, :, :3], cv2.COLOR_BGR2HSV)
    # 红黄都算：0~42 覆盖红到橙黄，170~180 覆盖红色的高色相端。
    warm = cv2.inRange(hsv, (0, 85, 175), (42, 255, 255))
    warm |= cv2.inRange(hsv, (170, 85, 175), (180, 255, 255))
    h, w = warm.shape
    warm[:int(h * _UI_TOP), :] = 0
    warm[int(h * _UI_BOTTOM):, :] = 0
    warm[:, :int(w * _UI_LEFT)] = 0
    warm[:, int(w * _UI_RIGHT):] = 0
    return warm, hsv[:, :, 0]



def flash_features(frame, now: float | None = None) -> FlashFeatures | None:
    """提取十字闪光特征，帧无效或完全没有暖色时返回 None。"""
    if not valid_frame(frame):
        return None
    warm, hue = _warm_mask(frame)
    if not warm.any():
        return None
    ky = cv2.getStructuringElement(cv2.MORPH_RECT, (1, _CLOSE_LEN))
    # 竖线是主判据，做纵向闭运算把被角色/特效截断的断口连起来；横线只作辅助，
    # 直接按行求覆盖率即可，省掉一次整帧闭运算。
    # inRange 给的是 0/255，除以 255 才是屏幕比例。
    cols = cv2.morphologyEx(warm, cv2.MORPH_CLOSE, ky).mean(axis=0) / 255.0
    rows = warm.mean(axis=1) / 255.0
    row, col = int(rows.argmax()), int(cols.argmax())
    peak = float(cols[col])
    # 竖线宽度：以峰值为基准，统计左右覆盖率仍在半峰以上的列数。提示线是 1~3 px，
    # 光柱、竖直 UI 边框会明显更宽。
    half = peak * 0.5
    left = col
    while left > 0 and cols[left - 1] >= half:
        left -= 1
    right = col
    while right < len(cols) - 1 and cols[right + 1] >= half:
        right += 1
    width = right - left + 1
    band = hue[:, max(0, left):right + 1]
    # 必须转 int16：uint8 上 hits-180 会回绕（170-180 变成 246），红色会被判成黄色。
    hits = band[warm[:, max(0, left):right + 1] > 0].astype(np.int16)
    folded = np.where(hits > 150, hits - 180, hits)
    total = float(warm.sum()) / 255.0
    # 交点附近 120×120 的暖色占比。整帧求和比 np.nonzero 快一个数量级。
    core = 0.0
    if total > 0:
        box = warm[max(0, row - 60):row + 60, max(0, col - 60):col + 60]
        core = float(box.sum()) / 255.0 / total
    return FlashFeatures(
        col_spread=peak,
        row_spread=float(rows[row]),
        col_width=width,
        hue=float(np.median(folded)) if hits.size else 0.0,
        row=row,
        col=col,
        area=float(warm.mean()) / 255.0,
        core=core,
        frame_time=time.monotonic() if now is None else now,
    )


class AttackFlashDetector:
    """逐帧喂入，画面出现十字闪光时返回特征，其余时刻返回 None。

    内部不做冷却：黄闪走格挡、红闪走闪避，两种动作各有自己的节流，放在调度器里
    按类型管理才不会互相吞掉。
    """

    # 竖线至少铺满多高的屏幕比例。0.25 能抓到提示线「刚亮起/快熄灭」的弱帧
    # （实测 0.28~0.33），比等它全亮早约 0.2s，反应窗口更宽。
    MIN_COL = 0.25
    # 竖线像素宽上限：真实提示线 2~7 px。定在 8 是为了排掉暴击爆光里的竖直光柱
    # （实测 11 px）和技能光柱（16 px 以上）。
    MAX_WIDTH = 8
    # 横线覆盖率下限：只要求画面里确实存在横向暖色亮痕，不要求贯穿。
    # 提示线刚亮起的那一两帧横线还没成形（实测 0.04），所以放到 0.03。
    MIN_ROW = 0.03
    # 暖色面积下限，过滤零星高光。
    MIN_AREA = 0.0015
    # 交点亮核占比上限：提示线是均匀细线（实测 0.01~0.09），暴击星光/爆炸的亮核
    # 会到 0.26。这是唯一能区分「四射星光」与「十字提示」的判据。
    MAX_CORE = 0.15
    # 采样帧落盘上限（校准期用）。
    DUMP_LIMIT = 12

    def __init__(self, dump_dir: str | Path | None = None) -> None:
        self.dump_dir = Path(dump_dir) if dump_dir else None
        self._dumped = 0
        # last 记录每一帧的特征（含没过阈值的），采样器拿它做校准数据。
        self.last: FlashFeatures | None = None
        self.last_time = -inf
        # last_hit 只记录真正命中的，低优先级动作（闪避）只认这个。
        self.last_hit: FlashFeatures | None = None
        self.last_hit_time = -inf
        self._last_log = -inf

    def poll(self, frame, now: float | None = None, min_col: float | None = None,
             min_area: float | None = None) -> FlashFeatures | None:
        """返回命中的闪光特征；不命中也会把特征留在 ``last`` 里供采样器使用。

        ``min_col`` / ``min_area`` 可临时放宽（狂暴期 Boss 连招变密，提示常被自己的
        特效遮掉半截），不传就用类里的默认值。
        """
        features = flash_features(frame, now)
        if features is None:
            return None
        self.last = features
        self.last_time = features.frame_time
        if features.col_spread < (self.MIN_COL if min_col is None else min_col):
            return None
        if features.col_width > self.MAX_WIDTH:
            return None
        if features.core > self.MAX_CORE:
            return None
        if (features.row_spread < self.MIN_ROW
                or features.area < (self.MIN_AREA if min_area is None else min_area)):
            return None
        self.last_hit = features
        self.last_hit_time = features.frame_time
        # 同一个提示会被连续几帧采到（50ms 一次），重复日志会把整场战斗刷满，
        # 这里按 0.3s 去重；判定结果不受影响。
        if features.frame_time - self._last_log >= 0.3:
            self._last_log = features.frame_time
            _logger.info(f"attack flash trigger: {features.describe()}")
            self._dump(frame, features)
        return features

    def recent(self, kind: str, window: float, now: float | None = None) -> FlashFeatures | None:
        """最近 ``window`` 秒内是否**命中过**指定类型的闪光（用于低优先级动作）。

        只看 ``last_hit``：早期版本读的是 ``last``，任何一帧暖色画面（右边缘的红色
        UI、技能余焰）都会被当成红闪，实测 4 分半的战斗里误触发 45 次闪避。
        """
        now = time.monotonic() if now is None else now
        features = self.last_hit
        if features is None or features.kind != kind:
            return None
        if now - self.last_hit_time > window:
            return None
        return features

    def reset(self) -> None:
        self.last = None
        self.last_time = -inf
        self.last_hit = None
        self.last_hit_time = -inf
        self._last_log = -inf

    def _dump(self, frame, features: FlashFeatures) -> None:
        if self.dump_dir is None or self._dumped >= self.DUMP_LIMIT:
            return
        try:
            self.dump_dir.mkdir(parents=True, exist_ok=True)
            name = f"flash-{time.strftime('%H%M%S')}-{features.kind}-{features.col_spread:.3f}.png"
            if cv2.imwrite(str(self.dump_dir / name), frame):
                self._dumped += 1
        except OSError as exc:
            _logger.warning(f"attack flash dump failed: {exc}")
