# 变更记录

本仓库保存 ok-ap 的**本地覆盖层**。官方每次发版都可能重写 `src/`，一旦覆盖，
本地战斗逻辑会静默失效（版本闸门拒绝还原时日志里有 `[SKIP-RESTORE]`）。
这里按时间倒序记录每次改了什么、为什么改、官方覆盖后怎么恢复。

格式：`日期 · 提交 · 触发版本 · 改动文件`

---

## 2026-12-05 · 检测阈值改按模板分别取 + 去重半径修正

**原因**：拿 `2026-12-05_11-03-24` 这批 33 张做全量回归，单一 0.78 阈值下
"命中 8 张"里混了噪声：天空/云、植被、UI 文字被 `radar_icon_flash` 缩到
32~36px 时能匹配到 0.73~0.79（逐张裁图确认全是空景）。同时 `1010013` 里
同一图标被报了两次（0.839 与 0.826，中心相距 11px）。

**改动**（`tools/scan_radar_samples.py`）：

| 项 | 改动 |
|---|---|
| 阈值 | 改为分模板：`radar_icon_full` 0.80、`radar_icon_flash` 0.86、`radar_icon` 0.82。`--thr` 不传即用分模板值，显式传入则统一覆盖 |
| 去重 | 半径 `max(16, 宽×0.6)` → `max(60, 宽×1.25)`，判定改用欧氏距离 |
| 未命中显示 | 「每张最高分」此前一律显示 `0.000`，现在输出真实最高分并标 `(未达阈值)`，能看出离阈值差多少 |

**验证**：同批 33 张，噪声命中全部消失；弗利斯城邦 8 个点的真标记稳定在
0.84~0.97。`1010005` 的 691m/488m、`1011004` 的 592m/415m 经标注图确认是
**两个不同标记**（各带自己的距离文字），不是重复，不要盲目加大合并半径。

---

## 2026-12-05 · 采样时序修正与目录重构

**原因**：V 显现标记的窗口只有约 80~90ms。原来用 `self.sleep(0.085)` 等，但执行器
`TaskExecutor.sleep` 按 100ms 粒度检查退出事件，实测会被拖到 0.1 之后，
`0.08s` 抓不到、`0.09s` 只剩闪光，中间窗口被跳过。

**改动**：

| 文件 | 改动 |
|---|---|
| `radar_sample_task.py` | 新增 `_grab_window()`：`perf_counter()` + `next_frame()` 逐帧逼近目标时刻，保留离目标最近的一帧；`_save_shot()` 独立出来 |
| 同上 | 「按V后等待(秒)」1.0 → **0.085**，实际延迟写进日志与任务面板 |
| 同上 | 新增「多帧窗口(毫秒)」：设 60~80 时把 `[目标, 目标+窗口]` 内每帧都存下，文件名带毫秒，用于标定 |
| 同上 | 目录由「按日期」改为「按运行开始时刻」：`samples/radar/2026-12-05_10-48-19/`。同一次运行内才跳过已完成 |
| 同上 | 新增「落地校验坐标」默认关：`_teleport_fast()` 跳过 `get_player_position()`，不再传送后重开地图读坐标（每点省 1~3 秒）。路牌式锚点仍走原实现 |
| `tools/scan_radar_samples.py` | 新增 `--all`，可扫全部历史运行目录（默认只取最新） |

**注意**：窗口模式每点会多 2~4 张 4K 图（各约 12MB），只在标定时机时开。

**检测侧同步修正（同批次）**：

用真实正样本（迷迹森林 116m/256m、贡多洛镇两个淡态标记）发现标记会随动画在
**三种形态**间循环，单模板只能覆盖一种相位，之前 0.88 阈值+单模板把「淡态」全漏了
（误判为"今天没有精灵"）。

| 形态 | 采样图 | 命中分数 | 匹配模板 |
|---|---|---|---|
| 完整渐变 | 迷迹森林 `_2` | 0.968 / 0.945 | `radar_icon_full` |
| 中心爆闪 | 迷迹森林 `_1` | 0.976 / 0.965 | `radar_icon_flash` |
| 半透明淡态 | 贡多洛镇 | 0.824 / 0.806 | `radar_icon_full` |

改动：`tools/templates/` 增加 `radar_icon_full.png`（80×92）与
`radar_icon_flash.png`（80×92），保留旧 `radar_icon.png`；
`scan_radar_samples.py` 改为多模板 × 多尺度 + 局部最大值找峰 + 距离去重，
可一次报出屏幕上的**全部**标记，默认阈值降到 **0.78**。

**结论**：形态相位是随机的（同一地点 `_1` 闪光、`_2` 完整，间隔 0.4 秒），
固定延迟无法保证抓到完整态。要稳定拿到完整形态，靠**多点连拍**（3~4 张、
间隔 0.25~0.3 秒）而不是死调一个延迟值。

---

## 2026-12-05 · `29bce63` · 触发版本 v0.9.0

**原因**：官方 v0.9.0 把入战数据重构成「战斗方案」，调用侧从
`Combat(task, META)` 统一改成 `Combat(task)`，meta 由
`src/combat/registry.py` 的 `selected_plan()` / `load_plan()` 提供。
本地 `combat.py` 原签名 `meta` 必填，4 个调用点会直接 TypeError。

**改动**：

| 文件 | 改动 |
|---|---|
| `src/combat/combat.py` | `__init__` 的 `meta` 改为可选；为 `None` 时 `ExitStack.enter_context(load_plan(selected_plan()))`；`_leave` 释放上下文。634 → 649 行 |
| `patches/ok_ap_autopatch.py` | `_RESTORE_BASELINE` 加入 `v0.9.0` |

**官方本次未改动** `src/char/base_char.py` 与 `src/image/combat_hud.py`，
属零冲突还原。官方 `combat.py` 的 75 行改动全部是方案加载机制，战斗本体未动。

**语义保持**：默认方案 = `meta.py` 的 META（`DefaultScheduler` 已被本仓库的
363 行版本覆盖）+ `chars=(None, None, None)`，即与 v0.8.x 的
`Combat(task, META)` 行为一致。

**已知限制**：在 GUI「战斗方案」页切换方案后需重启客户端才生效
（本地在 `__init__` 只加载一次，官方是每次入战重载）。

---

## 2026-12-05 · `31c7d2f` `d063b2a` `5cc8158` · 私有工具

**新增** `src/tasks/onetime/radar_sample_task.py`（雷达采样，私有工具）：

- 逐锚点 `teleport_to` → 按 V → 连拍 N 张 → 再按 V 关闭，按锚点名存档
- 单点失败不中断，`跳过已完成` 支持断点续跑
- `按日期分目录`（默认开）：跨天自动换目录，避免次日被误判为已完成
- 锚点范围筛选：全部 44 / 星脉 10 / 星脉＋简易 26 / 排除首领委托 29

**新增** `tools/scan_radar_samples.py` + `tools/templates/radar_icon.png`：
扫描采样图，按多尺度模板匹配找出画面里的特殊精灵标记。

**踩过的坑（务必保留）**：
- `cv2.imwrite` / `cv2.imread` 在 Windows 走窄字符 API，**中文路径会静默返回 False**。
  写盘一律 `cv2.imencode` + `Path.write_bytes`，读图一律 `np.fromfile` + `cv2.imdecode`。
- 采样图约 12MB/张（3840×2160），不进 git，`.gitignore` 已排除 `samples/`。

**补登**（12-03 之后一直未提交的工作）：
`src/char/_roles.py` 与 20 个角色按战斗定位重写；
`src/image/combat_hud.py` 并入官方 v0.8.1 血条双色带修复（299 行）。

---

## 2026-12-03 · `0227a4c` · 触发版本 v0.8.0

**原因**：官方 v0.8.0 新增刷闪功能，调用 `Combat.acquire_target()`。

**改动**：本地 `combat.py` 补齐 `acquire_target` 兼容；基线加 `v0.8.0`。
另：官方把路径管理与刷闪并入 `src/route/`，该目录不在 payload 内，无需处理。

---

## 2026-12-03 · `4bd2318` · 战斗逻辑修正

- 艾妮丝：E→R 释放顺序修正
- 破盾补刀：护盾破后补一记重击
- HUD 被遮挡（如小玉挥扇特效）时改为站桩，不空放技能

---

## 2026-12-03 · `c79469f` `7b09798` `727b637` · 还原器与基线

- `patches/ok_ap_autopatch.py`：整文件还原器 v2，幂等字符串补丁
- `patches/sitecustomize.py`：Python 启动时自动触发还原
- `deploy.py`：一键部署到 ok-ap 安装目录（写 payload + 补丁器）
- `727b637`：本地战斗逻辑首次备份，基线 `v0.7.0`
- 强制 LF 检出，避免 payload 与工作副本换行不一致导致误判

---

## 官方更新后的恢复流程

1. 看 `data/apps/ok-ap/app.json` 的 `current_version`，与 `_RESTORE_BASELINE` 比对。
2. 若不在基线内，日志里会有 `[SKIP-RESTORE]`，此时 `working/src/` 是官方原版，
   本地战斗逻辑**静默失效**（文件还在，但不生效）。
3. **先查官方这次碰了哪些文件**（关键，别直接放行）：

   ```bash
   cd data/apps/ok-ap/repo
   git diff --stat <旧版本>..<新版本> -- src/
   ```

   - 没碰 `base_char.py` / `combat_hud.py` / `default_scheduler.py` → 可零冲突还原
   - 碰了 `combat.py` → 必须核对调用侧签名（如 v0.9.0 的 `Combat(task)` 改动）
   - 碰了 `char/base_char.py` → 需把官方新方法并入本地 585 行版本，再还原
4. 把新版本号加入 `_RESTORE_BASELINE`，或临时设 `OKAP_FORCE_RESTORE=1`。
5. `python deploy.py`，然后重启 ok-ap。
6. 跑 `python tools/check_state.py` 确认各文件行数与 `local_baseline.json` 一致。

一键体检：

```bash
python tools/check_state.py
```
