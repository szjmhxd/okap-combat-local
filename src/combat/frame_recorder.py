"""战斗过程定时抓帧，供人工标注「哪些瞬间需要闪避/格挡」。

只在战斗内采样：按固定间隔存一张 JPEG，同时在 CSV 里记下当时的十字闪光特征。
标完之后可以用「该闪却没闪」和「不该闪却闪了」两组样本直接对阈值，比凭感觉调
``MIN_ROW`` / ``MIN_COL`` 可靠。一场战斗一个目录，结束时附带一个可勾选的
``index.html``，勾完直接导出标注 CSV。
"""

from __future__ import annotations

import csv
import html
import json
import time
from pathlib import Path

import cv2
from ok import Logger

from src.image.attack_flash import FlashFeatures, flash_features
from src.image.team_portraits import valid_frame

_logger = Logger.get_logger(__name__)

# 默认放在 working/logs/flash-sample 下，和运行日志放一起。
_DEFAULT_ROOT = Path(__file__).resolve().parents[2] / "logs" / "flash-sample"

_CSV_HEADER = ("index", "time_s", "file", "row_spread", "col_spread", "width", "area",
               "hue", "core", "triggered", "label")


class CombatFrameRecorder:
    """按间隔落盘战斗帧。每场战斗新建一个目录，``close()`` 时写出 CSV 和标注页。"""

    def __init__(self, interval: float = 0.25, max_frames: int = 800,
                 quality: int = 70, root: Path | str | None = None) -> None:
        self.interval = max(0.05, interval)
        self.max_frames = max(1, max_frames)
        self.quality = max(30, min(95, quality))
        self.root = Path(root) if root else _DEFAULT_ROOT
        self.session: Path | None = None
        self.rows: list[dict[str, object]] = []
        self._next_at = 0.0
        self._started_at = 0.0
        self._skipped = 0

    def maybe_save(self, frame, now: float, features: FlashFeatures | None = None,
                   triggered: bool = False) -> None:
        """够时间就存一帧。特征没传进来时自己算一遍，保证 CSV 每行都有数值。"""
        if not valid_frame(frame) or len(self.rows) >= self.max_frames:
            return
        if self.session is None:
            self._open(now)
        if now < self._next_at:
            return
        self._next_at = now + self.interval
        if features is None:
            try:
                features = flash_features(frame)
            except Exception as exc:  # 采样工具不该因为一次特征异常就断掉
                _logger.debug(f"flash features failed while recording: {exc}")
                features = None
        index = len(self.rows) + 1
        rel = now - self._started_at
        name = f"{index:04d}_{rel:07.2f}s.jpg"
        try:
            ok = cv2.imwrite(str(self.session / name), frame,
                             [cv2.IMWRITE_JPEG_QUALITY, self.quality])
        except Exception as exc:
            _logger.warning(f"record frame failed: {exc}")
            ok = False
        if not ok:
            self._skipped += 1
            return
        self.rows.append({
            "index": index,
            "time_s": round(rel, 2),
            "file": name,
            "row_spread": round(features.row_spread, 3) if features else "",
            "col_spread": round(features.col_spread, 3) if features else "",
            "area": round(features.area, 4) if features else "",
            "width": features.col_width if features else "",
            "hue": round(features.hue) if features else "",
            "core": round(features.core, 2) if features else "",
            "triggered": int(triggered),
            "label": "",
        })

    def close(self) -> None:
        """写 CSV 与标注页。没有采到帧就什么也不做。"""
        if self.session is None or not self.rows:
            self.session = None
            self.rows = []
            return
        try:
            with (self.session / "frames.csv").open("w", newline="", encoding="utf-8-sig") as handle:
                writer = csv.DictWriter(handle, fieldnames=_CSV_HEADER)
                writer.writeheader()
                writer.writerows(self.rows)
            (self.session / "index.html").write_text(self._label_page(), encoding="utf-8")
            _logger.info(f"combat frames recorded: {len(self.rows)} -> {self.session}")
        except OSError as exc:
            _logger.warning(f"write frame session failed: {exc}")
        finally:
            self.session = None
            self.rows = []

    def _open(self, now: float) -> None:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        directory = self.root / stamp
        suffix = 1
        while directory.exists():
            directory = self.root / f"{stamp}-{suffix}"
            suffix += 1
        directory.mkdir(parents=True, exist_ok=True)
        self.session = directory
        self._started_at = now
        self._next_at = now
        self.rows = []
        self._skipped = 0

    def _label_page(self) -> str:
        """生成可标注页：一帧一个卡片，标「闪避 / 格挡 / 红圈AOE / 不需要」。

        标签直接决定后面拿哪些帧去对阈值，所以除了十字闪光还要能标「地面红圈、
        扇形 AOE、红色波纹」这些没有十字但要躲的瞬间。数据走 JSON 注入，2000 帧
        也不会把 HTML 撑大。
        """
        items = []
        for row in self.rows:
            items.append({
                "i": row["index"], "f": row["file"], "t": row["time_s"],
                "r": row["row_spread"], "c": row["col_spread"], "a": row["area"],
                "w": row["width"], "h": row["hue"], "k": row["core"],
                "g": row["triggered"],
            })
        return (_PAGE_TEMPLATE
                .replace("__COUNT__", str(len(self.rows)))
                .replace("__DIR__", html.escape(self.session.name if self.session else ""))
                .replace("__KEY__", html.escape(self.session.name if self.session else "session"))
                .replace("__ITEMS__", json.dumps(items, ensure_ascii=False)))


_PAGE_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>战斗帧标注 · __DIR__</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#0f1115;color:#e6e9ee;font:13px/1.55 system-ui,'Microsoft YaHei',sans-serif}
header{position:sticky;top:0;z-index:9;background:#181c22;border-bottom:1px solid #2a3038;padding:10px 16px;display:flex;gap:12px;align-items:center;flex-wrap:wrap}
h1{font-size:14px;margin:0}
.pill{background:#232a32;border-radius:14px;padding:3px 11px;font-size:12px;color:#96a1ad}
.pill b{color:#f0c96a}
button{font:inherit;background:#2a313a;color:#cfd6dd;border:0;border-radius:6px;padding:6px 13px;font-size:12.5px;cursor:pointer}
button.primary{background:#2d6cdf;color:#fff}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:12px;padding:14px}
figure{margin:0;background:#181c22;border:1px solid #2a3038;border-radius:8px;overflow:hidden}
figure.dodge{border-color:#3b82f6;box-shadow:0 0 0 1px #3b82f6 inset}
figure.guard{border-color:#d9a33a;box-shadow:0 0 0 1px #d9a33a inset}
figure.aoe{border-color:#e05252;box-shadow:0 0 0 1px #e05252 inset}
figure.none{opacity:.3}
img{display:block;width:100%;height:auto;cursor:zoom-in}
figcaption{padding:6px 9px;font-size:11.5px;color:#8b95a1;font-family:ui-monospace,Consolas,monospace}
figcaption b{color:#e6e9ee;font-size:12.5px}
.tag{color:#f0c96a}
.acts{display:flex;gap:5px;padding:0 8px 9px}
.acts button{flex:1;padding:7px 0;font-size:11.5px}
.acts button.on-dodge{background:#3b82f6;color:#fff;font-weight:600}
.acts button.on-guard{background:#d9a33a;color:#1a1a1a;font-weight:600}
.acts button.on-aoe{background:#e05252;color:#fff;font-weight:600}
.acts button.on-none{background:#4a5560;color:#fff;font-weight:600}
</style></head><body>
<header>
<h1>战斗帧标注 · __DIR__</h1>
<span class="pill">共 <b>__COUNT__</b> 帧 · 已标 <b id="done">0</b></span>
<span class="pill">闪避=红闪/地面红圈/红色波纹 · 格挡=黄光十字（先闪后格）</span>
<button class="primary" onclick="exp()">导出 labels.csv</button>
<button onclick="localStorage.removeItem(KEY);location.reload()">清空</button>
</header>
<div class="grid" id="grid"></div>
<script>
const ITEMS = __ITEMS__;
const KEY = 'flash-__KEY__';
const st = JSON.parse(localStorage.getItem(KEY) || '{}');
const grid = document.getElementById('grid');
const BTNS = [['dodge','闪避'],['guard','格挡'],['aoe','红圈AOE'],['none','不需要']];
function render(){
  grid.innerHTML = '';
  let done = 0;
  ITEMS.forEach(it => {
    const s = st[it.i] || '';
    if (s) done++;
    const f = document.createElement('figure');
    f.className = s === 'dodge' ? 'dodge' : s === 'guard' ? 'guard' : s === 'aoe' ? 'aoe' : s === 'none' ? 'none' : '';
    f.innerHTML = `<a href="${it.f}" target="_blank"><img loading="lazy" src="${it.f}"></a>
      <figcaption><b>#${it.i}</b> ${it.t}s ${it.g ? '<span class="tag">· 已触发</span>' : ''}<br>
      c=${it.c} r=${it.r} a=${it.a} w=${it.w} h=${it.h}</figcaption>
      <div class="acts">${BTNS.map(([k, label]) =>
        `<button data-k="${k}" class="${s === k ? 'on-' + k : ''}">${label}</button>`).join('')}</div>`;
    f.querySelectorAll('button').forEach(b => b.onclick = () => {
      const k = b.dataset.k;
      if (st[it.i] === k) delete st[it.i]; else st[it.i] = k;
      localStorage.setItem(KEY, JSON.stringify(st)); render();
    });
    grid.appendChild(f);
  });
  document.getElementById('done').textContent = done;
}
function exp(){
  const lines = ['index,file,time_s,label'];
  ITEMS.forEach(it => lines.push(`${it.i},${it.f},${it.t},${st[it.i] || ''}`));
  const text = lines.join('\\n');
  const blob = new Blob([text], {type: 'text/csv;charset=utf-8'});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'labels-__DIR__.csv';
  a.click();
}
render();
</script>
</body></html>
"""
