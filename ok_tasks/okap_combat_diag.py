"""战斗诊断：给自动战斗补一份可开关的破盾（F）诊断日志与按间隔截图。

设计要点：
- 单文件实现，不改官方源码、不改战斗方案。删除本文件即完全移除（步骤见 docs/combat_diag.md）。
- 本任务只承载设置：``should_trigger`` / ``trigger`` / ``run`` 恒不执行，
  不需要在任务页里「启用」它，改设置即时生效（线程每 0.1s 读一次 config）。
- 一个守护线程负责：按间隔算盾徽数值（默认 0.1s）、记录盾徽窗口开合、按间隔截图，
  可选地在官方漏判时兜底按 F，并在 ``AutoCombatTask.send_key`` 上包一层探针，
  把每一次 F 都记下来。
- 文本日志走模块 logger，落在 ``logs/ok-script.log``，统一前缀 ``[okap-diag]``。
"""

from __future__ import annotations

import re
import shutil
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from ok import Logger, TriggerTask
from ok.util.file import get_relative_path

from src.core.base_game_task import BaseGameTask
from src.image.combat_hud import _shield_prompt, hud_crop
from src.icons import Icons

logger = Logger.get_logger(__name__)

TAG = "[okap-diag]"

# ── 设置项（键名即任务设置面板里的显示名） ─────────────────────────────
LOG_KEY = "战斗诊断日志"
SHOT_KEY = "战斗截图"
LOG_INTERVAL_KEY = "日志间隔 (秒)"
INTERVAL_KEY = "截图间隔 (秒)"
FALLBACK_KEY = "破盾兜底按F"
KEEP_KEY = "截图保留场次"
SHOT_WIDTH_KEY = "截图宽度 (像素)"
SHOT_QUALITY_KEY = "截图JPEG质量"

DEFAULT_LOG = True
DEFAULT_SHOT = True
DEFAULT_LOG_INTERVAL = 0.1
DEFAULT_INTERVAL = 0.1
DEFAULT_FALLBACK = False
DEFAULT_KEEP = 5
DEFAULT_SHOT_WIDTH = 3840  # 4K：不缩放（源帧更宽才缩），0 = 永远原分辨率
DEFAULT_SHOT_QUALITY = 95

# ── 采集参数 ────────────────────────────────────────────────────────
TICK = 0.05  # 监视线程节拍（秒），要比最小间隔 0.05 更快才跟得上
MIN_INTERVAL = 0.05  # 日志/截图间隔下限（秒）
STALE_FRAME = 2.0  # 帧超过这么久没更新就当它过期，不截图
SESSION_GAP = 15.0  # 脱战这么久之后再截图就另起一个目录
SHIELD_CROP_BOX = (1000, 390, 1120, 545)  # 盾徽 + F 键帽区域（1920x1080 设计坐标）
SESSION_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}$")

# ── 官方盾徽判定（src/image/combat_hud.py::_shield_prompt），只读不改 ──
# 数值日志复用同一套阈值，便于判断「差多少才没触发」。
SHIELD_BOX = (1033, 420, 1093, 480)
KEY_BOX = (1052, 500, 1076, 519)
GOLD_LOWER, GOLD_UPPER = (2, 65, 83), (34, 255, 255)
BRIGHT_MIN, GOLD_MIN = 0.20, 0.23
STROKE_MIN, GAP_MIN = 177.0, 14.0
BREAK_PRESS_INTERVAL = 0.35  # 官方 F 节流间隔，用来估算「本该按几次」


def shield_metrics(frame):
    """盾徽窗口的原始数值：(gold 占比, 亮像素比, 笔画亮度, 笔画-底色差)。

    与官方 ``_shield_prompt`` 使用同一组裁剪框与阈值，但返回原始数字，
    用于回答「为什么这次没按 F」——差在哪一项、差多少。
    """
    try:
        icon = hud_crop(frame, *SHIELD_BOX)
        if icon.ndim != 3 or icon.size == 0:
            return None
        hsv = cv2.cvtColor(icon, cv2.COLOR_BGR2HSV)
        gold = cv2.inRange(
            hsv,
            np.array(GOLD_LOWER, dtype=np.uint8),
            np.array(GOLD_UPPER, dtype=np.uint8),
        )
        bright = float(np.mean(icon.min(axis=2) > 194))
        ratio = float(np.count_nonzero(gold)) / max(1, gold.size)

        key = hud_crop(frame, *KEY_BOX).min(axis=2)
        strokes = float(
            min(
                key[3:7, 10:15].mean(axis=1).max(),
                key[8:12, 10:14].mean(axis=1).max(),
                key[6:16, 8:10].mean(),
            )
        )
        backdrop = float((key[7:9, 11:15].mean() + key[12:16, 11:15].mean()) / 2)
        return ratio, bright, strokes, strokes - backdrop
    except Exception:
        return None


def _metrics_from_frame(frame):
    """官方判定 + 原始数值，任一失败都返回 None。"""
    try:
        hit = bool(_shield_prompt(frame))
        values = shield_metrics(frame)
    except Exception:
        return None
    if values is None:
        return None
    return (hit,) + values


class _CombatDiag:
    """诊断守护线程：读设置、盯盾徽、记 F、按间隔截图。"""

    def __init__(self, owner: "OkapCombatDiagTask") -> None:
        self.owner = owner
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

        self._presses: deque[tuple[float, bool, bool, bool]] = deque(maxlen=500)
        self._probe_task = None
        self._probe_had_instance = False
        self._probe_prev = None

        self._combat_task = None
        self._clock = None
        self._session: Path | None = None
        self._shots = 0
        self._errors = 0
        self._warned_frame = False

        self._last_active = False
        self._last_window = False
        self._win_open_at: float | None = None
        self._windows = 0
        self._presses_total = 0
        self._last_metric = 0.0
        self._last_shot = 0.0
        self._last_shot_spec: tuple[int, int, int] | None = None

    # ── 生命周期 ────────────────────────────────────────────────
    @property
    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.alive:
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="okap-combat-diag", daemon=True
        )
        self._thread.start()
        logger.info(
            f"{TAG} 战斗诊断已启动：日志={self._bool(LOG_KEY, DEFAULT_LOG)}"
            f" 截图={self._bool(SHOT_KEY, DEFAULT_SHOT)}"
            f" 日志间隔={self._num(LOG_INTERVAL_KEY, DEFAULT_LOG_INTERVAL):.2f}s"
            f" 截图间隔={self._num(INTERVAL_KEY, DEFAULT_INTERVAL):.2f}s"
            f" 兜底F={self._bool(FALLBACK_KEY, DEFAULT_FALLBACK)}"
            f" 保留={int(self._num(KEEP_KEY, DEFAULT_KEEP))} 场"
            f" 截图宽度={int(self._num(SHOT_WIDTH_KEY, DEFAULT_SHOT_WIDTH))}"
            f" JPEG质量={int(self._num(SHOT_QUALITY_KEY, DEFAULT_SHOT_QUALITY))}"
        )

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=3.0)
        self._thread = None
        self._remove_probe()
        if self._presses_total or self._shots:
            logger.info(
                f"{TAG} 战斗诊断已停止：盾窗={self._windows} 次 "
                f"F={self._presses_total} 次 截图={self._shots} 张"
            )

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._tick()
            except Exception:
                self._errors += 1
                if self._errors <= 5:
                    logger.exception(f"{TAG} 诊断线程异常（已忽略，继续运行）")
            self._stop.wait(TICK)

    # ── 设置读取 ────────────────────────────────────────────────
    def _bool(self, key: str, default: bool) -> bool:
        config = self.owner.config
        value = config.get(key) if config is not None else None
        if value is None:
            value = self.owner.default_config.get(key, default)
        return bool(value)

    def _num(self, key: str, default: float) -> float:
        try:
            return float(self.owner.config_float(key, float(default)))
        except Exception:
            return float(default)

    # ── 目标任务与 F 探针 ───────────────────────────────────────
    def _resolve_combat_task(self):
        """找到正在跑的自动战斗任务，并保证 send_key 探针挂在其上。"""
        executor = self.owner.executor
        task = None
        for candidate in getattr(executor, "trigger_tasks", None) or ():
            if type(candidate).__name__ == "AutoCombatTask":
                task = candidate
                break
        if task is self._combat_task:
            return task
        self._remove_probe()
        self._combat_task = task
        self._install_probe(task)
        return task

    def _install_probe(self, task) -> None:
        if task is None or not hasattr(task, "send_key"):
            return
        try:
            had_instance = "send_key" in task.__dict__
            previous = task.__dict__.get("send_key")
            original = task.send_key
        except Exception:
            return

        def send_key(key, *args, **kwargs):
            if str(key).lower() == "f":
                self._record_press(task)
            return original(key, *args, **kwargs)

        task.send_key = send_key
        self._probe_task = task
        self._probe_had_instance = had_instance
        self._probe_prev = previous

    def _remove_probe(self) -> None:
        task = self._probe_task
        self._probe_task = None
        if task is None:
            return
        try:
            if self._probe_had_instance:
                task.send_key = self._probe_prev
            elif task.__dict__.get("send_key") is not None:
                del task.send_key
        except Exception:
            logger.debug(f"{TAG} 还原 send_key 探针失败", exc_info=True)

    def _record_press(self, task) -> None:
        """只做属性读取与入队：这行代码跑在官方 input_lock 里，不能做重活。"""
        try:
            state = getattr(getattr(task, "combat", None), "state", None)
            boss = getattr(state, "boss", None)
            self._presses.append(
                (
                    time.monotonic(),
                    bool(getattr(state, "hud_visible", False)),
                    bool(getattr(boss, "can_break_shield", False)),
                    bool(getattr(boss, "broken", False)),
                )
            )
            self._presses_total += 1
        except Exception:
            pass

    # ── 取帧 ────────────────────────────────────────────────────
    def _frame(self):
        """取当前帧的拷贝；帧过期或没有帧时返回 None，绝不触发新一次采集。"""
        executor = self.owner.executor
        last = getattr(executor, "_last_frame_time", 0) or 0
        if last and time.time() - last > STALE_FRAME:
            return None
        frame = None
        getter = getattr(executor, "nullable_frame", None)
        if callable(getter):
            frame = getter()
        if frame is None:
            frame = getattr(executor, "_frame", None)
        if frame is None:
            return None
        try:
            return frame.copy()
        except Exception:
            return None

    # ── 主节拍 ──────────────────────────────────────────────────
    def _tick(self) -> None:
        executor = self.owner.executor
        if getattr(executor, "exit_event", None) is not None and executor.exit_event.is_set():
            self._stop.set()
            return

        task = self._resolve_combat_task()
        if task is None:
            return
        self._clock = task
        combat = getattr(task, "combat", None)
        state = getattr(combat, "state", None)
        if combat is None or state is None:
            return

        log_on = self._bool(LOG_KEY, DEFAULT_LOG)
        shot_on = self._bool(SHOT_KEY, DEFAULT_SHOT)
        fallback_on = self._bool(FALLBACK_KEY, DEFAULT_FALLBACK)
        now = time.monotonic()
        active = bool(getattr(state, "active", False))

        if active != self._last_active:
            self._on_combat_edge(active, state, log_on, shot_on)
            self._last_active = active
        if not active:
            return

        hud = bool(getattr(state, "hud_visible", False))
        boss = getattr(state, "boss", None)
        can_break = bool(getattr(boss, "can_break_shield", False)) if boss is not None else False
        broken = bool(getattr(boss, "broken", False)) if boss is not None else False
        present = bool(getattr(boss, "present", False)) if boss is not None else False
        window = hud and can_break

        if window != self._last_window:
            self._on_window_edge(window, now, state, log_on, shot_on)
            self._last_window = window

        if log_on and self._presses:
            self._drain_presses(now, state)
        elif not log_on and self._presses:
            self._presses.clear()

        # 兜底按 F：官方在「首领血条缺失」时判 can_break_shield=False（present=0），
        # 盾徽实际在场也不按——这里只要 HUD 在、盾徽亮、没破过盾，就自己按一次。
        if fallback_on and hud and not can_break and not broken:
            self._fallback_break(state, log_on)

        if log_on and now - self._last_metric >= max(
            MIN_INTERVAL, self._num(LOG_INTERVAL_KEY, DEFAULT_LOG_INTERVAL)
        ):
            self._last_metric = now
            self._log_metrics(state, hud, can_break, broken, present)

        if shot_on and now - self._last_shot >= max(
            MIN_INTERVAL, self._num(INTERVAL_KEY, DEFAULT_INTERVAL)
        ):
            frame = self._frame()
            if frame is not None:
                self._last_shot = now
                self._save_shot(frame, hit=window, log_on=log_on)
            else:
                self._warn_stale()

    def _combat_t(self, state) -> float:
        """与官方战斗日志一致的战斗内相对时间（秒）。

        ``state.started_at`` 来自自动战斗任务的 ``active_time()``，所以这里
        也必须用同一个时钟，否则暂停累计会让时间轴错位。
        """
        clock = self._clock or self.owner
        try:
            return float(clock.active_time()) - float(getattr(state, "started_at", 0.0) or 0.0)
        except Exception:
            return 0.0

    def _on_combat_edge(self, active, state, log_on, shot_on) -> None:
        if active:
            self._win_open_at = None
            self._last_window = False
            self._last_metric = 0.0
            self._last_shot = 0.0
            self._session = None
            if log_on:
                logger.info(f"{TAG} 入战")
            return
        if self._session is not None:
            folder = self._session
            self._session = None
            if log_on:
                logger.info(f"{TAG} 脱战，截图存于 {folder}")
        elif log_on:
            logger.info(f"{TAG} 脱战")
        self._win_open_at = None
        self._last_window = False

    def _on_window_edge(self, window: bool, now: float, state, log_on: bool, shot_on: bool) -> None:
        if window:
            self._windows += 1
            self._win_open_at = now
            if log_on:
                logger.info(f"{TAG} 盾窗 开 t={self._combat_t(state):.2f}s")
            if shot_on:
                frame = self._frame()
                if frame is not None:
                    self._save_shot(frame, hit=True, log_on=log_on, tag="盾窗")
            return
        started = self._win_open_at if self._win_open_at is not None else now
        duration = max(0.0, now - started)
        presses = sum(1 for press in self._presses if press[0] >= started)
        expected = duration / BREAK_PRESS_INTERVAL
        if log_on:
            note = " ⚠ 一次都没按" if presses == 0 and duration >= BREAK_PRESS_INTERVAL else ""
            logger.info(
                f"{TAG} 盾窗 闭 t={self._combat_t(state):.2f}s 持续={duration:.2f}s "
                f"F={presses} 次 预期≈{expected:.1f} 次{note}"
            )
        self._win_open_at = None

    def _drain_presses(self, now: float, state) -> None:
        presses = list(self._presses)
        self._presses.clear()
        previous = None
        for stamp, hud, can_break, broken in presses:
            gap = "" if previous is None else f" 距上次={stamp - previous:.2f}s"
            previous = stamp
            since = ""
            if self._win_open_at is not None:
                since = f" 距窗开={stamp - self._win_open_at:.2f}s"
            logger.info(
                f"{TAG} F 按下 t={self._combat_t(state):.2f}s{since}{gap} "
                f"hud={int(hud)} boss={int(can_break)} broken={int(broken)}"
            )

    def _fallback_break(self, state, log_on: bool) -> None:
        """官方漏判时兜底按 F。

        官方 ``Combat.try_break_shield`` 第一道 if 是 ``state.boss.can_break_shield``，
        而首领血条缺失时 ``read_boss_state`` 直接短路返回全 False，盾徽再亮也不按。
        这里复用官方同一把 ``input_lock`` 与 0.35s 节流（共享 ``_last_break_press``），
        保证和官方按 F 不会互相打架；识别用官方 ``_shield_prompt``，避免两套阈值。
        """
        combat = getattr(self._combat_task, "combat", None)
        if combat is None:
            return
        frame = self._frame()
        if frame is None:
            return
        try:
            if not _shield_prompt(frame):
                return
            now = self._clock.active_time() if self._clock is not None else time.monotonic()
            if now - combat._last_break_press < BREAK_PRESS_INTERVAL:
                return
            with combat.input_lock:
                combat._last_break_press = now
                self._combat_task.send_key("f")
        except Exception:
            logger.debug(f"{TAG} 兜底按 F 失败", exc_info=True)
            return
        if log_on:
            logger.info(f"{TAG} 兜底按 F t={self._combat_t(state):.2f}s（官方判定未按，自行补按）")

    def _log_metrics(self, state, hud: bool, can_break: bool, broken: bool, present: bool) -> None:
        frame = self._frame()
        if frame is None:
            return
        values = _metrics_from_frame(frame)
        if values is None:
            return
        hit, gold, bright, strokes, gap = values
        # 只在「有东西可看」时打印：盾窗开着、HUD 可见，或数值已接近阈值。
        near = gold >= 0.10 or bright >= 0.10 or strokes >= 150.0
        if not (hud or hit or near):
            return
        warn = ""
        if hit and not (hud and can_break):
            warn = " ⚠ 数值达标但官方判定未按"
        logger.info(
            f"{TAG} shield t={self._combat_t(state):.2f}s hit={int(hit)} hud={int(hud)} "
            f"present={int(present)} boss={int(can_break)} broken={int(broken)} "
            f"gold={gold:.2f}(≥{GOLD_MIN}) bright={bright:.2f}(≥{BRIGHT_MIN}) "
            f"strokes={strokes:.0f}(>{STROKE_MIN:.0f}) gap={gap:.0f}(>{GAP_MIN:.0f}){warn}"
        )

    # ── 截图 ────────────────────────────────────────────────────
    def _new_session(self) -> Path | None:
        try:
            base = Path(get_relative_path("screenshots", "combat"))
            base.mkdir(parents=True, exist_ok=True)
            folder = base / datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            folder.mkdir(parents=True, exist_ok=True)
            self._prune(base)
            return folder
        except Exception:
            logger.exception(f"{TAG} 创建截图目录失败，本次战斗不再截图")
            return None

    def _prune(self, base: Path) -> None:
        keep = max(1, int(self._num(KEEP_KEY, DEFAULT_KEEP)))
        try:
            sessions = sorted(
                (path for path in base.iterdir() if path.is_dir() and SESSION_RE.match(path.name)),
                reverse=True,
            )
        except Exception:
            return
        for stale in sessions[keep:]:
            try:
                shutil.rmtree(stale, ignore_errors=True)
            except Exception:
                pass

    def _save_shot(self, frame, *, hit: bool, log_on: bool, tag: str = "") -> None:
        if self._session is None:
            self._session = self._new_session()
            if self._session is None:
                return
        folder = self._session
        try:
            height, width = frame.shape[:2]
            limit = int(self._num(SHOT_WIDTH_KEY, DEFAULT_SHOT_WIDTH))
            quality = int(
                min(100, max(50, self._num(SHOT_QUALITY_KEY, DEFAULT_SHOT_QUALITY)))
            )
            saved_w, saved_h = width, height
            # 0 = 永远原分辨率；否则只在源帧更宽时缩小，绝不放大。
            if limit > 0 and width > limit:
                scale = limit / width
                saved_w = limit
                saved_h = max(1, round(height * scale))
                frame = cv2.resize(
                    frame, (saved_w, saved_h), interpolation=cv2.INTER_AREA
                )
            self._shots += 1
            if (saved_w, saved_h, quality) != self._last_shot_spec:
                self._last_shot_spec = (saved_w, saved_h, quality)
                logger.info(
                    f"{TAG} 截图分辨率：源帧 {width}x{height} → 保存 {saved_w}x{saved_h}"
                    f"（宽度上限 {limit if limit > 0 else '原分辨率'}，JPEG q={quality}）"
                )
            stamp = datetime.now().strftime("%H%M%S")
            suffix = f"_{tag}" if tag else ""
            name = f"{self._shots:03d}_{stamp}{suffix}.jpg"
            ok, buffer = cv2.imencode(
                ".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), quality]
            )
            if not ok:
                return
            (folder / name).write_bytes(buffer.tobytes())
            if hit:
                crop = hud_crop(frame, *SHIELD_CROP_BOX)
                crop_ok, crop_buffer = cv2.imencode(".png", crop)
                if crop_ok:
                    (folder / f"{self._shots:03d}_盾徽.png").write_bytes(crop_buffer.tobytes())
            if log_on:
                logger.info(f"{TAG} 截图 {folder / name}")
        except Exception:
            logger.exception(f"{TAG} 截图失败")

    def _warn_stale(self) -> None:
        if not self._warned_frame:
            self._warned_frame = True
            logger.warning(f"{TAG} 取不到新帧（窗口可能未捕获），截图与数值日志暂缓")


class OkapCombatDiagTask(BaseGameTask, TriggerTask):
    """战斗诊断：只提供设置，不参与任务调度。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "战斗诊断"
        self.description = "自动战斗的破盾（F）诊断日志与按间隔截图，改设置即时生效，无需启用本任务。"
        self.icon = Icons.Trigger
        self.default_config.update(
            {
                LOG_KEY: DEFAULT_LOG,
                SHOT_KEY: DEFAULT_SHOT,
                LOG_INTERVAL_KEY: DEFAULT_LOG_INTERVAL,
                INTERVAL_KEY: DEFAULT_INTERVAL,
                FALLBACK_KEY: DEFAULT_FALLBACK,
                KEEP_KEY: DEFAULT_KEEP,
                SHOT_WIDTH_KEY: DEFAULT_SHOT_WIDTH,
                SHOT_QUALITY_KEY: DEFAULT_SHOT_QUALITY,
            }
        )
        self.config_description.update(
            {
                LOG_KEY: "盾徽窗口开合、每一次 F 按下、盾徽数值（present/hit/gold/bright/strokes/gap 与官方阈值）写入 logs/ok-script.log，前缀 [okap-diag]。",
                SHOT_KEY: "按下面的间隔把战斗帧存成 JPEG 到 screenshots/combat/，宽度与质量由「截图宽度」「截图JPEG质量」控制，盾窗开启时另存一张盾徽区域 PNG。",
                LOG_INTERVAL_KEY: "盾徽数值日志间隔（秒），最小 0.05；默认 0.1，为之后红闪/黄闪判断留数据。",
                INTERVAL_KEY: "截图间隔（秒），最小 0.05；默认 0.1。注意 0.1s 一张约 160MB/场（1280 宽），磁盘吃紧就调大。",
                FALLBACK_KEY: "官方在首领血条缺失时判不了破盾（present=0 盾徽亮也不按 F），开启后由诊断线程识别盾徽并兜底按 F（与官方共用 0.35s 节流）。先关着看一轮日志确认 present=0 再打开。",
                KEEP_KEY: "只保留最近这么多场截图目录，更早的自动删除，防止磁盘被占满。",
                SHOT_WIDTH_KEY: "截图最大宽度（像素）。默认 3840（4K）：源帧不超过它就不缩放，直接存原分辨率；0 = 永远原分辨率。调小可省磁盘。改完下一张截图生效，无需重启。",
                SHOT_QUALITY_KEY: "截图 JPEG 质量（50-100），默认 95。越高越清晰、文件越大；识别图标建议 ≥90。改完下一张截图生效，无需重启。",
            }
        )
        self.config_type.update(
            {
                LOG_INTERVAL_KEY: {"min": 0.05, "max": 60.0, "step": 0.05},
                INTERVAL_KEY: {"min": 0.05, "max": 60.0, "step": 0.05},
                KEEP_KEY: {"min": 1, "max": 50, "step": 1},
                SHOT_WIDTH_KEY: {"min": 0, "max": 7680, "step": 64},
                SHOT_QUALITY_KEY: {"min": 50, "max": 100, "step": 1},
            }
        )
        self._diag: _CombatDiag | None = None

    # ── 任务本身不做任何事 ──────────────────────────────────────
    def should_trigger(self) -> bool:
        """本任务只承载设置，永远不进入调度。"""
        return False

    def trigger(self) -> bool:
        return False

    def run(self) -> bool:
        return False

    def on_create(self) -> None:
        super().on_create()
        self._diag = _CombatDiag(self)
        self._diag.start()

    def on_destroy(self) -> None:
        diag = self._diag
        self._diag = None
        if diag is not None:
            diag.stop()
        super().on_destroy()
