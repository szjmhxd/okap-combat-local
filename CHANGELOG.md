# 变更记录

本仓库保存 ok-ap 的**本地覆盖层**。官方每次发版都可能重写 `src/`，一旦覆盖，
本地战斗逻辑会静默失效（版本闸门拒绝还原时日志里有 `[SKIP-RESTORE]`）。
这里按时间倒序记录每次改了什么、为什么改、官方覆盖后怎么恢复。

格式：`日期 · 提交 · 触发版本 · 改动文件`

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
