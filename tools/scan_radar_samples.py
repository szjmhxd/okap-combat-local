"""扫描雷达采样截图，找出画面里含「特殊精灵标记」的图片。

用法：
    python tools/scan_radar_samples.py                 # 扫 samples/radar 下最新日期目录
    python tools/scan_radar_samples.py <目录>          # 扫指定目录
    python tools/scan_radar_samples.py <目录> --thr 0.90 --save-hits

判定方式：多尺度模板匹配（灰度 TM_CCOEFF_NORMED）。
模板 tools/templates/radar_icon.png 取自实际截图，图标固定尺寸不随距离缩放，
因此尺度只在 0.35~1.05 之间小范围搜索（覆盖 4K→1920 缩放的两种可能）。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

TPL_PATH = Path(__file__).resolve().parent / "templates" / "radar_icon.png"
SCALES = np.arange(0.35, 1.06, 0.05)
WORK_WIDTH = 1920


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


def scan(gray, tpl_gray):
    """返回 (最高分, 对应尺度, 左上角坐标, 模板尺寸)。"""
    best = (0.0, 0.0, (0, 0), (0, 0))
    for scale in SCALES:
        tw = max(10, int(tpl_gray.shape[1] * scale))
        th = max(10, int(tpl_gray.shape[0] * scale))
        if tw > gray.shape[1] or th > gray.shape[0]:
            continue
        interp = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
        tpl = cv2.resize(tpl_gray, (tw, th), interpolation=interp)
        res = cv2.matchTemplate(gray, tpl, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, loc = cv2.minMaxLoc(res)
        if max_val > best[0]:
            best = (float(max_val), float(scale), loc, (tw, th))
    return best


def resolve_dir(arg: str | None) -> Path:
    if arg:
        return Path(arg)
    root = Path(__file__).resolve().parent.parent / "samples" / "radar"
    dated = sorted([p for p in root.glob("*") if p.is_dir() and p.name[:2] == "20"])
    return dated[-1] if dated else root


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", nargs="?", help="截图目录，默认最新日期目录")
    parser.add_argument("--thr", type=float, default=0.88, help="判定阈值，默认 0.88")
    parser.add_argument("--save-hits", action="store_true", help="把命中区域裁出来存 _hits/")
    args = parser.parse_args()

    if not TPL_PATH.exists():
        print(f"模板缺失：{TPL_PATH}", file=sys.stderr)
        return 2
    tpl = read_image(TPL_PATH)
    if tpl is None:
        print(f"模板读取失败：{TPL_PATH}", file=sys.stderr)
        return 2
    tpl_gray = cv2.cvtColor(tpl, cv2.COLOR_BGR2GRAY)

    target = resolve_dir(args.directory)
    files = sorted([p for p in target.rglob("*.png") if "_hits" not in p.parts])
    if not files:
        print(f"目录里没有图片：{target}")
        return 1

    print(f"扫描 {len(files)} 张：{target}   模板 {tpl.shape[1]}x{tpl.shape[0]}   阈值 {args.thr}")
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
        score, scale, loc, size = scan(gray, tpl_gray)
        hit = score >= args.thr
        rows.append((score, scale, loc, size, path, image, hit))

    hits = [r for r in rows if r[6]]
    rows.sort(key=lambda r: -r[0])

    print("\n=== 命中 ===")
    if not hits:
        print("  无。这批截图里没有特殊精灵标记。")
    for score, scale, loc, size, path, image, _ in sorted(hits, key=lambda r: -r[0]):
        cx, cy = loc[0] + size[0] // 2, loc[1] + size[1] // 2
        rel = path.relative_to(target)
        print(f"  {score:.3f}  scale={scale:.2f}  中心=({cx},{cy})  {rel}")
        if args.save_hits:
            pad = 40
            x0, y0 = max(0, cx - size[0] // 2 - pad), max(0, cy - size[1] // 2 - pad)
            x1 = min(image.shape[1], cx + size[0] // 2 + pad)
            y1 = min(image.shape[0], cy + size[1] // 2 + pad)
            out = target / "_hits" / f"{path.stem}.png"
            write_image(out, image[y0:y1, x0:x1])

    print("\n=== 最高分前 5（含未命中）===")
    for score, scale, loc, size, path, _, hit in rows[:5]:
        rel = path.relative_to(target)
        print(f"  {score:.3f}  scale={scale:.2f}  {rel}")

    scores = [r[0] for r in rows]
    if scores:
        print(f"\n分数分布：mean={np.mean(scores):.3f}  median={np.median(scores):.3f}  max={max(scores):.3f}")
        print(f"命中 {len(hits)} / {len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
