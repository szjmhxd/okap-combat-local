"""按大地图逐点扫描特殊精灵：传送 -> 按 V -> 截图 -> 立即识别 -> 命中即暂停通知。

与 ``RadarSampleTask`` 的区别：那个是"先全部拍下来、事后离线扫"，
这个是"边拍边判、发现就停"，用于实际蹲精灵。

流程（默认大地图顺序：新芽山谷 -> 弗利斯城邦）：

1. 逐点传送、按 V、抓一帧、模板匹配；
2. 该点无标记 -> 下一个点；
3. 有标记 -> 存图、写断点、ESC 暂停游戏、响铃 + 通知，任务结束；
4. 一个大地图所有点跑完都没标记 -> 记为"已清空"，换下一个大地图；
5. 所有大地图都清空 -> 记为 done，下次启动直接提示，不再空跑。

重启后的续跑规则（状态存 ``<存档根>/state.json``，按日期自动重置）：

- 上次在弗利斯城邦命中过 -> 这次从弗利斯城邦的第一个点重跑（新芽山谷已清空，跳过）；
- 弗利斯城邦这次跑完仍无标记 -> 收尾，不再回头；
- 想强制全部重来，把「忽略已清空记录」打开，或清掉 state.json。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import cv2
import numpy as np

from ok.task.exceptions import TaskDisabledException

from src.core.base_mixin.map_mixin import MapUnavailableError
from src.data.game_map import map_catalog

from .radar_sample_task import (
    EXCLUDE_HOME_AND_VILLAGE,
    _CATEGORY_FILTERS,
    _EXCLUDED_AREAS,
    _as_float,
    _as_int,
    _safe_name,
    RadarSampleTask,
)

try:  # 仅 Windows 有
    import winsound
except Exception:  # noqa: BLE001
    winsound = None

DEFAULT_ROOT = r"C:/Game-OneDragon/okap-combat-local/samples/radar_hunt"
DEFAULT_TPL = r"C:/Game-OneDragon/okap-combat-local/tools/templates"


class _HuntStop(Exception):
    """本次任务正常收尾（命中即停），用来跳出扫描循环。

    **不要用 FinishedException 代替它**：框架的 ``TaskExecutor.execute()`` 对
    FinishedException 是 ``break`` 出主循环再 ``destroy()``，执行器线程随之结束；
    而 ``start()`` 只在 ``thread is None`` 时才重新建线程，所以线程死了不会复活。
    结果是任务 enabled=True 但没人消费，界面一直显示"排队中"，点停止再运行也无效，
    只有重启 ok-ap 才能恢复。正常 ``return`` 走的是 ``task.disable()`` +
    ``task_done`` 那条路，线程活着，可以反复运行。
    """


WORK_WIDTH = 1920
# 截图统一缩到 1920 宽后，实测真标记宽度稳定在 40px（模板宽 80px），
# 对应尺度 0.50；上下各取一档覆盖 36~44px，容错分辨率/UI 缩放差异。
# 尺度档数直接决定耗时：13 档约 2.8s/帧，3 档约 1.2s/帧，实测结论一致。
SCALES = [0.45, 0.50, 0.55]
TPL_THR = {"radar_icon_full": 0.80, "radar_icon_flash": 0.86, "radar_icon": 0.82}
DEFAULT_THR = 0.80
NMS_MIN = 60           # 欧氏去重半径，小于图标+距离文字会被拆成两个峰
MAX_HITS = 12


class RadarHuntTask(RadarSampleTask):
    """逐点扫描特殊精灵，命中即停。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "雷达狩猎"
        self.description = (
            "按大地图顺序逐个传送点扫描：传送 -> 按 V -> 截图 -> 识别。"
            "该点没有标记就继续下一个点；发现标记立即存图、ESC 暂停并通知。"
            "大地图跑完仍无标记会记下来，重启后从命中过的大地图接着跑。"
        )
        self.default_config = {
            "大地图顺序": "新芽山谷,弗利斯城邦",
            "锚点范围": "星脉＋简易节点",
            "单点试跑": "-",
            "存档目录": DEFAULT_ROOT,
            "模板目录": DEFAULT_TPL,
            "命中阈值": 0.0,
            "按V后等待(秒)": 0.085,
            "传送后等待(秒)": 1.2,
            "传送失败重试": 1,
            "再按V关闭雷达": True,
            "每点截图数": 2,
            "涂黑左下角ID": True,
            "命中后按ESC暂停": True,
            "命中后播放提示音": True,
            "通知Webhook": "",
            "忽略已清空记录": False,
            "重置进度": False,
            "完成后打开目录": False,
        }
        self.config_type = dict(self.config_type)
        self.config_type.update(
            {
                "大地图顺序": {"type": "text_edit"},
                "模板目录": {"type": "text_edit"},
                "命中阈值": {"type": "text_edit"},
                "通知Webhook": {"type": "text_edit"},
            }
        )
        self._tpls: list[tuple[str, np.ndarray]] | None = None

    # ── 主流程 ─────────────────────────────────────────
    def run(self):
        root = Path(str(self.config.get("存档目录") or DEFAULT_ROOT))
        run_dir = root / time.strftime("%Y-%m-%d_%H-%M-%S")
        state_path = root / "state.json"
        try:
            run_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.log_warning(f"无法创建存档目录 {run_dir}：{exc}", notify=True)
            return

        state = self._load_state(state_path)
        if bool(self.config.get("重置进度", False)):
            state = self._fresh_state()
            self._save_state(state_path, state)
            self.log_info("已按配置重置进度。")

        areas = self._resolve_areas()
        if not areas:
            self.log_warning("大地图顺序里没有匹配到任何区域，检查配置。", notify=True)
            return

        if state.get("done") and not bool(self.config.get("忽略已清空记录", False)):
            self.log_info(
                "所有大地图都已确认无标记（state.json 里 done=true）。"
                "要重跑请打开「重置进度」或「忽略已清空记录」。",
                notify=True,
            )
            return

        targets = self._resume_plan(areas, state)
        if not targets:
            self.log_info("没有需要扫描的大地图，直接收尾。", notify=True)
            self._finish_all(state_path, state)
            return

        order = " -> ".join(a.name for a, _ in targets)
        self.log_info(f"雷达狩猎开始：{order}（上次命中：{self._last_hit_text(state)}）")
        self.info_set("进度", f"0/{len(targets)} 个大地图")

        incomplete: list[str] = []
        try:
            for area_index, (area, points) in enumerate(targets, 1):
                self.info_set("当前大地图", area.name)
                shot_ok, shot_fail = self._scan_area(area, points, run_dir, state, state_path)
                self.info_set("进度", f"{area_index}/{len(targets)} 个大地图")

                if shot_fail:
                    incomplete.append(area.name)
                    self.log_warning(
                        f"{area.name}：{shot_fail} 个点截图失败，未记为已清空（下次启动会重跑这个大地图）。",
                        notify=True,
                    )
                    continue
                if shot_ok == 0:
                    incomplete.append(area.name)
                    self.log_warning(f"{area.name}：没有一个点成功截图（多半是传送全失败），未记为已清空。")
                    continue

                state.setdefault("clean_areas", [])
                if area.name not in state["clean_areas"]:
                    state["clean_areas"].append(area.name)
                self._save_state(state_path, state)
                self.log_info(f"{area.name}：{shot_ok} 个点全部无标记，记为已清空。")
        except _HuntStop:
            self.info_set("结果", "命中已暂停")
            self.log_info(
                "本轮因命中特殊精灵结束，游戏已按 ESC 暂停。"
                "抓完后直接再运行本任务即可从该大地图续跑。",
                notify=True,
            )
            return

        if incomplete:
            state["done"] = False
            self._save_state(state_path, state)
            self.log_warning(
                f"本轮有大地图没扫完整：{'、'.join(incomplete)}。"
                "不标记完成，下次启动会重跑这些大地图。",
                notify=True,
            )
            self.info_set("结果", "未完成")
            return

        self._finish_all(state_path, state)

    def _scan_area(self, area, points, run_dir, state, state_path) -> tuple[int, int]:
        """扫完一个大地图的所有点。有命中会抛 _HuntStop，不会返回。

        返回 (成功判定的点数, 截图失败数)。截图失败绝不能被当成"无标记"，
        否则一张图都没写出去也会把整个大地图记成"已清空"。
        """
        area_dir = run_dir / _safe_name(area.name)
        total = len(points)
        shot_ok = shot_fail = 0
        for index, point in enumerate(points, 1):
            stem = f"{point.id}_{_safe_name(point.name)}"
            self.info_set("当前点", f"{index}/{total} {point.name}")

            try:
                self._teleport_with_retry(area, point)
            except (TaskDisabledException, _HuntStop):
                raise
            except Exception as exc:  # noqa: BLE001 - 单点传送失败不影响整轮
                self.log_warning(f"[{index}/{total}] 传送失败：{area.name}/{point.name} - {type(exc).__name__}: {exc}")
                continue

            try:
                frame, delay, shot = self._grab(area_dir, stem)
            except (TaskDisabledException, _HuntStop):
                raise
            except Exception as exc:  # noqa: BLE001
                shot_fail += 1
                self.log_warning(f"[{index}/{total}] 截图失败：{area.name}/{point.name} - {type(exc).__name__}: {exc}")
                continue

            shot_ok += 1
            hits, best = self._detect(frame)
            self.log_info(
                f"[{index}/{total}] {area.name}/{point.name}："
                f"{'命中 %d 个' % len(hits) if hits else '无标记'}，"
                f"最高分 {best:.3f}，V 后 {delay * 1000:.0f}ms"
            )

            if hits:
                self._on_hit(area, point, frame, hits, shot, state, state_path)
                raise _HuntStop  # 已暂停+通知，这次任务到此为止

            for extra in range(1, max(1, _as_int(self.config.get("每点截图数"), 2))):
                # 备用帧：只为了事后复核，不参与判定（同一个点再判一次意义不大）。
                self.sleep(0.35)
                frame2 = self.frame
                if frame2 is not None:
                    self._save_shot(area_dir, f"{stem}_{extra + 1}", frame2, bool(self.config.get("涂黑左下角ID", True)))
        return shot_ok, shot_fail

    # ── 命中处理 ───────────────────────────────────────
    def _on_hit(self, area, point, frame, hits, shot, state, state_path) -> None:
        score, cx, cy, tw, tname = hits[0]
        marked = self._annotate(frame, hits)
        mark_path = str(Path(shot).with_name(Path(shot).stem + "_hit.jpg"))
        self._write_image(Path(mark_path), marked)

        state["last_hit"] = {
            "area": area.name,
            "area_id": area.id,
            "point_id": point.id,
            "name": point.name,
            "score": round(score, 3),
            "hits": len(hits),
            "shot": shot,
            "marked": mark_path,
            "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        state["round"] = _as_int(state.get("round"), 0) + 1
        state["done"] = False
        self._save_state(state_path, state)

        detail = "、".join(f"{s:.2f}@({x},{y})" for s, x, y, _, _ in hits)
        self.log_warning(
            f"发现特殊精灵标记：{area.name}/{point.name}（{len(hits)} 个：{detail}）",
            notify=True,
        )
        self.info_set("命中", f"{area.name}/{point.name}")

        if bool(self.config.get("命中后播放提示音", True)):
            self._beep()
        if bool(self.config.get("命中后按ESC暂停", True)):
            self.press_key("esc", after_sleep=1.0)
        self._post_webhook(area, point, score, len(hits), mark_path)

    # ── 传送 ───────────────────────────────────────────
    def _teleport_with_retry(self, area, point) -> None:
        tries = max(1, _as_int(self.config.get("传送失败重试"), 1) + 1)
        wait = _as_float(self.config.get("传送后等待(秒)"), 1.2)
        last: Exception | None = None
        for attempt in range(tries):
            try:
                self._teleport_fast(area, point)
                self.sleep(wait)
                return
            except (TaskDisabledException, _HuntStop):
                raise
            except MapUnavailableError as exc:
                last = exc
                if attempt + 1 < tries:
                    self.log_info(f"传送没找到锚点，重试 {attempt + 2}/{tries}：{point.name}")
                    self.sleep(0.6)
        if last is not None:
            raise last

    # ── 抓帧 ───────────────────────────────────────────
    def _grab(self, area_dir: Path, stem: str):
        """按 V，抓目标时刻的一帧并存盘；返回 (原始帧, 实际延迟, 存盘路径)。"""
        # _save_shot 只写文件不建目录，子目录不存在会 Errno 2（第一版就栽在这）。
        area_dir.mkdir(parents=True, exist_ok=True)
        wait = _as_float(self.config.get("按V后等待(秒)"), 0.085)
        self.press_key("v", after_sleep=0)
        grabs = self._grab_window(wait, 0)
        if not grabs:
            raise RuntimeError("取不到游戏画面")
        frame, delay = grabs[0]
        shot = self._save_shot(area_dir, stem, frame, bool(self.config.get("涂黑左下角ID", True)))
        if bool(self.config.get("再按V关闭雷达", True)):
            self.press_key("v", after_sleep=0.5)
        return frame, delay, shot

    # ── 识别 ───────────────────────────────────────────
    def _templates(self) -> list[tuple[str, np.ndarray]]:
        if self._tpls is not None:
            return self._tpls
        tpl_dir = Path(str(self.config.get("模板目录") or DEFAULT_TPL))
        loaded: list[tuple[str, np.ndarray]] = []
        for path in sorted(tpl_dir.glob("*.png")):
            image = self._read_image(path)
            if image is None:
                self.log_warning(f"模板读取失败：{path}")
                continue
            loaded.append((path.stem, cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)))
        if not loaded:
            self.log_warning(f"模板目录里没有可用 png：{tpl_dir}", notify=True)
        self._tpls = loaded
        return loaded

    def _detect(self, frame) -> tuple[list[tuple], float]:
        """返回 ([(分数, 中心x, 中心y, 宽, 模板名)], 全图最高分)。"""
        templates = self._templates()
        if not templates:
            return [], 0.0

        image = frame
        h, w = image.shape[:2]
        if w != WORK_WIDTH:
            image = cv2.resize(image, (WORK_WIDTH, int(h * WORK_WIDTH / w)), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

        override = _as_float(self.config.get("命中阈值"), 0.0)
        kernel = np.ones((9, 9), dtype=np.uint8)
        raw: list[tuple[float, int, int, int, str]] = []
        best = 0.0
        for name, tpl in templates:
            thr = override if override > 0 else TPL_THR.get(name, DEFAULT_THR)
            for scale in SCALES:
                tw = max(10, int(tpl.shape[1] * scale))
                th = max(10, int(tpl.shape[0] * scale))
                if tw >= gray.shape[1] or th >= gray.shape[0]:
                    continue
                resized = cv2.resize(tpl, (tw, th), interpolation=cv2.INTER_AREA)
                res = cv2.matchTemplate(gray, resized, cv2.TM_CCOEFF_NORMED)
                if res.size:
                    best = max(best, float(res.max()))
                local_max = cv2.dilate(res, kernel)
                ys, xs = np.where((res >= thr) & (res >= local_max - 1e-6))
                for x, y in zip(xs.tolist(), ys.tolist()):
                    raw.append((float(res[y, x]), x + tw // 2, y + th // 2, tw, name))

        raw.sort(reverse=True)
        kept: list[tuple[float, int, int, int, str]] = []
        for score, cx, cy, tw, name in raw:
            radius = max(NMS_MIN, int(tw * 1.25))
            if any((cx - kx) ** 2 + (cy - ky) ** 2 <= radius ** 2 for _, kx, ky, _, _ in kept):
                continue
            kept.append((score, cx, cy, tw, name))
            if len(kept) >= MAX_HITS:
                break
        return kept, best

    def _annotate(self, frame, hits):
        h, w = frame.shape[:2]
        scale = 960.0 / w
        small = cv2.resize(frame, (960, int(h * scale)), interpolation=cv2.INTER_AREA)
        for score, cx, cy, tw, _ in hits:
            sx, sy = int(cx * scale), int(cy * scale)
            half = max(18, int(tw * scale))
            cv2.rectangle(small, (sx - half, sy - half), (sx + half, sy + half), (0, 0, 255), 2)
            cv2.putText(small, f"{score:.2f}", (sx - half, max(12, sy - half - 6)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 255), 2)
        return small

    # ── 通知 ───────────────────────────────────────────
    def _beep(self) -> None:
        if winsound is None:
            return
        try:
            for freq in (880, 1180, 880, 1180):
                winsound.Beep(freq, 180)
        except Exception:  # noqa: BLE001 - 没声卡/被占用就算了
            pass

    def _post_webhook(self, area, point, score, hits, marked) -> None:
        """把命中消息 POST 到「通知Webhook」。

        WorkBuddy 的 QQ/微信通道只支持「从聊天窗口下发指令」，没有给外部脚本的
        推送接口，所以这里留一个通用出口：填什么地址就发什么格式。
        - 企业微信 / 钉钉机器人：按它们的 text 消息体发；
        - 其它（ntfy、自建中转、OneBot 网关）：发扁平 JSON，字段见下。
        """
        url = str(self.config.get("通知Webhook") or "").strip()
        if not url:
            return
        text = f"发现特殊精灵\n{area.name} / {point.name}\n分数 {score:.3f}，标记 {hits} 个\n{marked}"
        if "qyapi.weixin.qq.com" in url or "oapi.dingtalk.com" in url:
            body = {"msgtype": "text", "text": {"content": text}}
        else:
            body = {
                "title": "发现特殊精灵",
                "body": text,
                "area": area.name,
                "point": point.name,
                "score": round(score, 3),
                "hits": hits,
                "image": marked,
            }
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        try:
            import urllib.request

            req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=5).read()
            self.log_info("Webhook 通知已发送。")
        except Exception as exc:  # noqa: BLE001
            self.log_warning(f"Webhook 通知失败：{type(exc).__name__}: {exc}")

    # ── 状态 ───────────────────────────────────────────
    @staticmethod
    def _fresh_state() -> dict:
        return {
            "date": time.strftime("%Y-%m-%d"),
            "clean_areas": [],
            "last_hit": None,
            "done": False,
            "round": 0,
        }

    def _load_state(self, path: Path) -> dict:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("state 不是对象")
        except (OSError, ValueError):
            data = self._fresh_state()
        if data.get("date") != time.strftime("%Y-%m-%d"):
            # 跨天自动重置：昨天的"已清空"不能拿来跳过今天
            data = self._fresh_state()
        for key, default in self._fresh_state().items():
            data.setdefault(key, default)
        return data

    def _save_state(self, path: Path, state: dict) -> None:
        state["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(path)
        except OSError as exc:
            self.log_warning(f"写状态失败：{exc}")

    def _finish_all(self, state_path: Path, state: dict) -> None:
        state["done"] = True
        state["last_hit"] = None
        self._save_state(state_path, state)
        self.log_info("所有大地图都扫完了，没有发现特殊精灵标记。", notify=True)
        self.info_set("结果", "全部无标记")

    @staticmethod
    def _last_hit_text(state: dict) -> str:
        hit = state.get("last_hit") or {}
        if not hit:
            return "无"
        return f"{hit.get('area')}/{hit.get('name')} {hit.get('at')}"

    # ── 目标解析 ───────────────────────────────────────
    def _resolve_areas(self) -> list:
        """按「大地图顺序」取区域；填「全部」则用地图目录顺序（排除家园/夏露露村）。"""
        catalog = {area.name: area for area in map_catalog().values()}
        raw = str(self.config.get("大地图顺序") or "新芽山谷,弗利斯城邦")
        if raw.strip() in ("全部", "all"):
            names = [name for name in catalog if name not in _EXCLUDED_AREAS]
        else:
            names = [part.strip() for part in raw.replace("、", ",").replace(";", ",").split(",") if part.strip()]
        picked = []
        for name in names:
            area = catalog.get(name)
            if area is None:
                self.log_warning(f"大地图顺序里的「{name}」不存在，跳过。")
                continue
            picked.append(area)
        return picked

    def _resume_plan(self, areas: list, state: dict) -> list[tuple]:
        """决定这次从哪个大地图开始，返回 [(area, points)]。"""
        filters = _CATEGORY_FILTERS.get(str(self.config.get("锚点范围", "星脉＋简易节点")), None)
        ignore_clean = bool(self.config.get("忽略已清空记录", False))
        clean = set(state.get("clean_areas") or [])

        single = str(self.config.get("单点试跑", "-") or "-")
        if single not in ("", "-"):
            hit = self._single.get(single)
            if hit is not None:
                area, point = hit
                return [(area, [point])]
            self.log_warning(f"单点试跑的选择无效：{single}，改按大地图顺序执行。")

        last_hit = state.get("last_hit") or {}
        resume_name = last_hit.get("area")
        names = [a.name for a in areas]

        if resume_name in names:
            # 上次在这个大地图命中过：从它的第一个点重跑（前面的大地图不重复扫）
            start = names.index(resume_name)
            self.log_info(f"续跑：上次在 {resume_name} 命中，这次从该大地图的第一个点重来。")
        else:
            start = 0
            if not ignore_clean:
                while start < len(areas) and areas[start].name in clean:
                    start += 1

        plan = []
        for area in areas[start:]:
            points = [p for p in area.waypoints if filters is None or p.category in filters]
            if not points:
                continue
            plan.append((area, points))
        return plan

    # ── 图像读写（中文路径） ───────────────────────────
    @staticmethod
    def _read_image(path: Path):
        try:
            buf = np.fromfile(str(path), dtype=np.uint8)
            return cv2.imdecode(buf, cv2.IMREAD_COLOR)
        except (OSError, ValueError):
            return None

    @staticmethod
    def _write_image(path: Path, image) -> bool:
        ext = path.suffix or ".png"
        ok, buf = cv2.imencode(ext, image)
        if not ok:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(buf.tobytes())
        return True
