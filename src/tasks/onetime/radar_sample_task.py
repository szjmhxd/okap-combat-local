"""逐锚点采集雷达（V）截图，产出特殊精灵图标的样本集。

每个锚点的动作序列：
    传送并校验落地 -> 等待镜头稳定 -> 按 V 打开雷达 -> 连拍 N 张 -> 再按 V 关闭。

图片按 ``<存档目录>/<区域>/<锚点ID>_<锚点名>_<序号>.png`` 存档，
同目录写 ``manifest.json`` 记录每个锚点的成功/失败与耗时，便于断点续跑和排查。

这是私有覆盖层内容（okap-combat-local），走 payload 还原，不随官方更新丢失。
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import cv2

from ok.task.exceptions import FinishedException, TaskDisabledException
from src.config import make_bottom_left_black
from src.core.base_game_task import BaseGameTask
from src.data.game_map import map_catalog
from src.icons import Icons

# 默认存档目录：放在私有仓库内的 samples/ 下，既固定又不会被 ok-ap 的
# screenshots 目录清理策略（超 300MB 清空 / 7 天前删除）误删。
DEFAULT_OUTPUT = r"C:/Game-OneDragon/okap-combat-local/samples/radar"

# 锚点类别过滤。类别来自 assets/map/*/map.json 的 teleports[].category。
_CATEGORY_FILTERS: dict[str, set[str] | None] = {
    "全部": None,
    "仅星脉节点": {"transfer_node"},
    "星脉＋简易节点": {"transfer_node", "sub_transfer_node"},
    "排除首领与委托": {"transfer_node", "sub_transfer_node", "cross_map_transfer", "abyss_tower"},
}

# 区域下拉的快捷项。家园是路牌交互、夏露露村只有 2 个点，
# 批量采集时通常直接跳过，省得每个点都卡一次超时。
EXCLUDE_HOME_AND_VILLAGE = "全部（排除家园与夏露露村）"
_EXCLUDED_AREAS = {"家园", "夏露露村"}

_ILLEGAL = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def _safe_name(name: str) -> str:
    """把锚点名转成 Windows 安全文件名，保留中文与「·」等可读字符。"""
    cleaned = _ILLEGAL.sub("_", str(name)).strip().strip(". ")
    return cleaned or "unnamed"


def _as_int(value, default: int) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _as_float(value, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class RadarSampleTask(BaseGameTask):
    """遍历传送点，按 V 截图存档。

    不调用战斗、不主动移动，只做「传送 -> 按 V -> 截图 -> 关雷达」。
    单个锚点失败只记日志并继续，结尾统一汇总。
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "雷达采样"
        self.icon = Icons.Task
        self.description = (
            "逐个传送点传送过去，按下 V 打开雷达后连拍截图，"
            "按锚点名存档到固定目录，用于特殊精灵雷达图标的样本集。"
        )
        self.default_config = {
            "单点试跑": "-",
            "存档目录": DEFAULT_OUTPUT,
            "锚点范围": "全部",
            "区域": "全部",
            "每点截图数": 2,
            "按V后等待(秒)": 1.0,
            "截图间隔(秒)": 0.4,
            "传送后等待(秒)": 1.2,
            "再按V关闭雷达": True,
            "按日期分目录": True,
            "跳过已完成": True,
            "涂黑左下角ID": True,
            "完成后打开目录": False,
        }

        # 单点试跑的下拉项：先跑一个点确认 V 的弹出时机，再放开批量。
        self._single: dict[str, tuple] = {}
        single_groups: dict[str, list[str]] = {}
        for area in map_catalog().values():
            keys = single_groups.setdefault(area.name, [])
            for point in area.waypoints:
                key = f"{area.id}/{point.id}"
                self._single[key] = (area, point)
                keys.append(key)

        self.config_type = {
            "单点试跑": {
                "type": "drop_down",
                "options": ["-"] + list(self._single),
                "option_groups": {"（不启用）": ["-"], **single_groups},
                "option_labels": {
                    "-": "（不启用，按下面的范围跑）",
                    **{key: point.name for key, (_, point) in self._single.items()},
                },
            },
            "存档目录": {"type": "text_edit"},
            "锚点范围": {"type": "drop_down", "options": list(_CATEGORY_FILTERS)},
            "区域": {
                "type": "drop_down",
                "options": ["全部", EXCLUDE_HOME_AND_VILLAGE]
                + [area.name for area in map_catalog().values()],
            },
        }

    # ── 主流程 ─────────────────────────────────────────
    def run(self):
        out_root = Path(str(self.config.get("存档目录") or DEFAULT_OUTPUT))
        # 按日期分目录：同一天重跑走「跳过已完成」，跨天自动换目录，
        # 避免昨天跑完的点在新的一天被误判为已完成而全部跳过。
        if bool(self.config.get("按日期分目录", True)):
            out_root = out_root / time.strftime("%Y-%m-%d")
        try:
            out_root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.log_warning(f"无法创建存档目录 {out_root}：{exc}", notify=True)
            return

        targets = self._collect_targets()
        total = len(targets)
        if not total:
            self.log_warning("当前筛选条件下没有可采集的传送点。", notify=True)
            return

        self.log_info(f"雷达采样开始：{total} 个锚点 -> {out_root}")
        records: list[dict] = []
        done = failed = skipped = 0
        started = time.time()

        for index, (area, point) in enumerate(targets, 1):
            area_dir = out_root / _safe_name(area.name)
            stem = f"{point.id}_{_safe_name(point.name)}"

            if bool(self.config.get("跳过已完成", True)) and (area_dir / f"{stem}_1.png").exists():
                skipped += 1
                self.log_info(f"[{index}/{total}] 跳过（已有截图）：{area.name} / {point.name}")
                records.append(self._record(area, point, "skip", [], "", 0.0))
                continue

            began = time.time()
            try:
                self.teleport_to(area.id, point.id)
            except (TaskDisabledException, FinishedException):
                raise
            except Exception as exc:  # noqa: BLE001 - 单点失败不影响整体
                failed += 1
                reason = f"{type(exc).__name__}: {exc}"
                self.log_warning(f"[{index}/{total}] 传送失败：{area.name} / {point.name} - {reason}")
                records.append(self._record(area, point, "fail", [], reason, time.time() - began))
                self._write_manifest(out_root, records)
                continue

            try:
                files = self._capture(area_dir, stem)
            except (TaskDisabledException, FinishedException):
                raise
            except Exception as exc:  # noqa: BLE001
                failed += 1
                reason = f"{type(exc).__name__}: {exc}"
                self.log_warning(f"[{index}/{total}] 截图失败：{area.name} / {point.name} - {reason}")
                records.append(self._record(area, point, "fail", [], reason, time.time() - began))
            else:
                done += 1
                self.log_info(
                    f"[{index}/{total}] 完成：{area.name} / {point.name} -> {len(files)} 张",
                    images=None,
                )
                records.append(self._record(area, point, "ok", files, "", time.time() - began))

            self._write_manifest(out_root, records)
            self.info_set("进度", f"{index}/{total}")

        elapsed = time.time() - started
        summary = f"雷达采样结束：成功 {done}，失败 {failed}，跳过 {skipped}，用时 {elapsed / 60:.1f} 分钟。"
        self.log_info(summary, notify=True)
        self.info_set("结果", f"{done}/{total}")
        failed_items = [r for r in records if r["status"] == "fail"]
        if failed_items:
            listing = "；".join(f"{r['area']}/{r['name']}" for r in failed_items[:8])
            self.log_warning(f"未成功的锚点：{listing}{' 等' if len(failed_items) > 8 else ''}")
        if bool(self.config.get("完成后打开目录", False)):
            try:
                os.startfile(str(out_root))  # noqa: S606 - Windows 桌面端
            except OSError as exc:
                self.log_warning(f"打开目录失败：{exc}")

    # ── 采集 ───────────────────────────────────────────
    def _capture(self, area_dir: Path, stem: str) -> list[str]:
        """按 V 打开雷达，连拍 N 张，再关闭雷达。返回图片路径列表。"""
        area_dir.mkdir(parents=True, exist_ok=True)

        self.sleep(_as_float(self.config.get("传送后等待(秒)"), 1.2))
        self.press_key("v", after_sleep=0)
        self.sleep(_as_float(self.config.get("按V后等待(秒)"), 1.0))

        count = max(1, _as_int(self.config.get("每点截图数"), 2))
        gap = _as_float(self.config.get("截图间隔(秒)"), 0.4)
        black_uid = bool(self.config.get("涂黑左下角ID", True))
        files: list[str] = []

        for idx in range(count):
            if idx:
                self.sleep(gap)
            frame = self.frame
            if frame is None:
                self.sleep(0.2)
                frame = self.frame
            if frame is None:
                raise RuntimeError("取不到游戏画面")

            shot = frame.copy()
            if black_uid:
                shot = make_bottom_left_black(shot)

            path = area_dir / f"{stem}_{idx + 1}.png"
            # cv2.imwrite 在 Windows 上走窄字符 API，中文路径会静默返回 False，
            # 而区域名/锚点名都是中文，所以先编码再用 Python 写盘。
            encoded, buffer = cv2.imencode(".png", shot)
            if not encoded:
                raise RuntimeError(f"PNG 编码失败：{path.name}")
            try:
                path.write_bytes(buffer.tobytes())
            except OSError as exc:
                raise RuntimeError(f"写入失败：{path}（{exc}）") from exc
            files.append(str(path))

        if bool(self.config.get("再按V关闭雷达", True)):
            self.press_key("v", after_sleep=0.6)
        return files

    def _collect_targets(self) -> list[tuple]:
        """按配置筛选要跑的 (区域, 锚点)，保持地图与锚点的原始顺序。"""
        single = str(self.config.get("单点试跑", "-") or "-")
        if single not in ("", "-"):
            hit = self._single.get(single)
            if hit is not None:
                return [hit]
            self.log_warning(f"单点试跑的选择无效：{single}，改按范围执行。")

        filters = _CATEGORY_FILTERS.get(str(self.config.get("锚点范围", "全部")), None)
        area_choice = str(self.config.get("区域", "全部"))
        exclude = _EXCLUDED_AREAS if area_choice == EXCLUDE_HOME_AND_VILLAGE else set()
        only = None if area_choice in ("全部", EXCLUDE_HOME_AND_VILLAGE) else area_choice

        targets = []
        for area in map_catalog().values():
            if area.name in exclude:
                continue
            if only is not None and area.name != only:
                continue
            for point in area.waypoints:
                if filters is not None and point.category not in filters:
                    continue
                targets.append((area, point))
        return targets

    @staticmethod
    def _record(area, point, status: str, files: list[str], error: str, elapsed: float) -> dict:
        return {
            "area": area.name,
            "area_id": area.id,
            "point_id": point.id,
            "name": point.name,
            "category": point.category,
            "status": status,
            "files": files,
            "error": error,
            "elapsed": round(elapsed, 2),
            "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }

    def _write_manifest(self, out_root: Path, records: list[dict]) -> None:
        """每跑完一个锚点就落盘，中途中断也能看到已完成的部分。"""
        payload = {
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "output": str(out_root),
            "counts": {
                "total": len(records),
                "ok": sum(1 for r in records if r["status"] == "ok"),
                "fail": sum(1 for r in records if r["status"] == "fail"),
                "skip": sum(1 for r in records if r["status"] == "skip"),
            },
            "records": records,
        }
        tmp = out_root / "manifest.json.tmp"
        try:
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(out_root / "manifest.json")
        except OSError as exc:
            self.log_warning(f"写 manifest 失败：{exc}")
