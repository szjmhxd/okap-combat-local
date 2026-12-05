"""扫描雷达采样截图，找出画面里含「特殊精灵标记」的图片。

用法：
    python tools/scan_radar_samples.py                 # 扫 samples/radar 下最新运行目录
    python tools/scan_radar_samples.py --all           # 扫全部历史运行目录
    python tools/scan_radar_samples.py <目录>
    python tools/scan_radar_samples.py --thr 0.78 --save-hits

判定方式：多模板 × 多尺度模板匹配（灰度 TM_CCOEFF_NORMED），
再用局部最大值 + 距离去重找出画面里的**所有**标记（一屏可能同时有多个）。

模板放 tools/templates/*.png，会自动全部加载：
    radar_icon_full.png   完整渐变形态（约 0.94~0.98）
    radar_icon_flash.png  中心爆闪形态（约 0.94~0.97）
    radar_icon.png        早期样本裁出的旧模板（兜底）

同一个标记会随动画在几种形态间循环，单模板只能覆盖其中一种相位，
所以三种都带上，取各模板各尺度的最高分。半透明「淡态」约 0.78~0.82，
低于默认阈值时会被漏掉；需要更灵敏时用 --thr 0.76。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

TPL_DIR = Path(__file__).resolve().parent / "templates"
SCALES = np.arange(0.40, 1.06, 0.05)
WORK_WIDTH = 1920
NMS_RATIO = 1.25  # 去重半径 = 模板宽度 × 该比例（不小于 NMS_MIN）
NMS_MIN = 60       # 图标整体约 40px + 下方距离文字；半径小于此会把同一标记拆成两个峰
DEFAULT_THR = 0.78
# 各模板单独阈值：flash 是中心爆闪形态，缩到 32~36px 时对天空/植被纹理极敏感，
# 0.73~0.79 区间几乎全是噪声（实测误报），所以单独抬高。
TEMPLATE_THR = {"radar_icon_full": 0.80, "radar_icon_flash": 0.86, "radar_icon": 0.82}


def read_image(path: Path):
    """cv2.imread 在 Windows 不支持中文路径，统一走 imdecode。"""
    buf = np.fromfile(str(path), dtype=np.uint8)
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)


def write_image(path: Path, image) -> bool:
    ext = path.suffix or ".png"
    ok, buf = cv2.imencode(ext, image)
    if not ok:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(buf.tobytes())
    return True


def load_templates() -> list[tuple[str, np.ndarray]]:
    templates = []
    for path in sorted(TPL_DIR.glob("*.png")):
        image = read_image(path)
        if image is None:
            print(f"[模板读取失败] {path.name}", file=sys.stderr)
            continue
        templates.append((path.stem, cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)))
    return templates


def find_peaks(gray: np.ndarray, templates, threshold: float | None = None,
               per_template: bool = True) -> tuple[list[tuple[float, int, int, int, str]], float]:
    """返回 ([(分数, 中心x, 中心y, 模板宽, 模板名)], 全图最高原始分数)。

    第二个值是"不看阈值"的全局最高分，未命中时也能看出离阈值差多少。
    threshold 显式传入时对所有模板统一生效；为 None 时按 TEMPLATE_THR 分模板取阈值。
    """
    raw: list[tuple[float, int, int, int, str]] = []
    best = 0.0
    kernel = np.ones((9, 9), dtype=np.uint8)
    for name, tpl in templates:
        thr = threshold if threshold is not None else TEMPLATE_THR.get(name, DEFAULT_THR)
        for scale in SCALES:
            tw = max(10, int(tpl.shape[1] * scale))
            th = max(10, int(tpl.shape[0] * scale))
            if tw >= gray.shape[1] or th >= gray.shape[0]:
                continue
            interp = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
            resized = cv2.resize(tpl, (tw, th), interpolation=interp)
            res = cv2.matchTemplate(gray, resized, cv2.TM_CCOEFF_NORMED)
            if res.size:
                best = max(best, float(res.max()))
            # 局部最大值：抑制同一目标周围的连续高分点
            local_max = cv2.dilate(res, kernel)
            ys, xs = np.where((res >= thr) & (res >= local_max - 1e-6))
            for x, y in zip(xs.tolist(), ys.tolist()):
                raw.append((float(res[y, x]), x + tw // 2, y + th // 2, tw, name))

    raw.sort(reverse=True)
    kept: list[tuple[float, int, int, int, str]] = []
    for score, cx, cy, tw, name in raw:
        radius = max(NMS_MIN, int(tw * NMS_RATIO))
        if any((cx - kx) ** 2 + (cy - ky) ** 2 <= radius ** 2 for _, kx, ky, _, _ in kept):
            continue
        kept.append((score, cx, cy, tw, name))
        if len(kept) >= 12:
            break
    return kept, best


def resolve_dir(arg: str | None, scan_all: bool = False) -> Path:
    if arg:
        return Path(arg)
    root = Path(__file__).resolve().parent.parent / "samples" / "radar"
    if scan_all:
        return root
    dated = sorted([p for p in root.glob("*") if p.is_dir() and p.name[:2] == "20"])
    return dated[-1] if dated else root


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", nargs="?", help="截图目录，默认最新运行目录")
    parser.add_argument("--thr", type=float, default=None,
                        help="统一判定阈值；不传则按模板分别取（full .80 / flash .86 / 旧模板 .82）")
    parser.add_argument("--save-hits", action="store_true", help="把命中区域裁出来存 _hits/")
    parser.add_argument("--all", action="store_true", help="扫 samples/radar 下所有运行目录")
    parser.add_argument("--verbose", action="store_true", help="连未命中的图也列出最高分")
    args = parser.parse_args()

    templates = load_templates()
    if not templates:
        print(f"没有可用模板：{TPL_DIR}", file=sys.stderr)
        return 2

    target = resolve_dir(args.directory, args.all)
    files = sorted([p for p in target.rglob("*.png") if "_hits" not in p.parts])
    if not files:
        print(f"目录里没有图片：{target}")
        return 1

    names = "、".join(f"{n}({t.shape[1]}x{t.shape[0]})" for n, t in templates)
    print(f"扫描 {len(files)} 张：{target}")
    thr_text = f"统一 {args.thr}" if args.thr is not None else "、".join(
        f"{n}:{TEMPLATE_THR.get(n, DEFAULT_THR)}" for n, _ in templates)
    print(f"模板 {len(templates)} 个：{names}   阈值 {thr_text}")

    rows = []
    for path in files:
        image = read_image(path)
        if image is None:
            print(f"  [读取失败] {path.name}")
            continue
        h, w = image.shape[:2]
        if w != WORK_WIDTH:
            image = cv2.resize(image, (WORK_WIDTH, int(h * WORK_WIDTH / w)), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        peaks, best = find_peaks(gray, templates, args.thr)
        rows.append((peaks, path, image, best))

    rows.sort(key=lambda r: -(r[0][0][0] if r[0] else r[3]))

    hit_count = 0
    print("\n=== 命中 ===")
    for peaks, path, image, _ in rows:
        if not peaks:
            continue
        hit_count += 1
        print(f"  {path.relative_to(target)}   命中 {len(peaks)} 个")
        for score, cx, cy, tw, name in peaks:
            print(f"      {score:.3f}  中心=({cx},{cy})  {name} 宽{tw}")
            if args.save_hits:
                pad = int(tw * 1.1)
                x0, y0 = max(0, cx - pad), max(0, cy - pad)
                x1, y1 = min(image.shape[1], cx + pad), min(image.shape[0], cy + pad)
                out = target / "_hits" / f"{path.stem}_{score:.3f}.png"
                write_image(out, image[y0:y1, x0:x1])

    if not hit_count:
        print("  无。这批截图里没有达到阈值的标记。")

    print("\n=== 每张最高分 ===")
    show = rows if args.verbose else rows[:8]
    for peaks, path, _, best in show:
        mark = "" if peaks else "  (未达阈值)"
        top = peaks[0][0] if peaks else best
        print(f"  {top:.3f}  {path.relative_to(target)}{mark}")

    scores = [r[0][0][0] if r[0] else r[3] for r in rows]
    if scores:
        print(f"\n分数分布：mean={np.mean(scores):.3f}  median={np.median(scores):.3f}  max={max(scores):.3f}")
        print(f"命中 {hit_count} / {len(rows)} 张")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
