# -*- coding: utf-8 -*-
"""离线验证连连看界面的两个 OCR 文字锚点（PP-OCRv6，ok-ap 同款引擎）。

左上「奇波好伙伴」标题、右下「剩余奇波 N」标签 —— 编辑网格等误判界面上
两个区域都应无识别结果。不依赖任务框架，直接用 onnxocr。

用法：
    <app>/python/python.exe tools/ocr_probe.py

预期（2026-12-09 实测）：
    kibo_edit_grid.jpg（编辑网格）    两个区域都「（无识别结果）」
    kibo_pairgame_title.jpg（真界面） 左上「奇波好伙伴」1.0、右下「剩余奇波」1.0
"""
import sys
from pathlib import Path

import cv2

from onnxocr.onnx_paddleocr import ONNXPaddleOcr

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
IMAGES = [
    ("编辑网格(误判现场)", SAMPLES / "kibo_edit_grid.jpg"),
    ("真连连看界面", SAMPLES / "kibo_pairgame_title.jpg"),
]
# 相对坐标 (x0, y0, x1, y1)，对任意分辨率成立；与 _kibo_text_confirm 一致
REGIONS = [
    ("左上标题", 0.005, 0.005, 0.18, 0.09),
    ("右下剩余", 0.75, 0.78, 0.97, 0.95),
]


def main():
    ocr = ONNXPaddleOcr(use_angle_cls=False, use_npu=False, use_openvino=False)
    for label, path in IMAGES:
        img = cv2.imread(str(path))
        if img is None:
            print(f"[SKIP] 缺少样本 {path}")
            continue
        h, w = img.shape[:2]
        print(f"=== {label} ({path.name}, {w}x{h}) ===")
        for name, x0, y0, x1, y1 in REGIONS:
            crop = img[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)]
            try:
                result = ocr.ocr(crop)
                rows = result[0] if result else []
                texts = [(t, round(float(c), 3)) for _, (t, c) in (rows or [])]
                print(f"  [{name}] {texts if texts else '（无识别结果）'}")
            except Exception as e:
                print(f"  [{name}] 异常: {e!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
