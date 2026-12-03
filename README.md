# okap-combat-local

ok-ap 本地战斗逻辑备份。用于在 ok-ap 官方自动更新（`AUTO_UPDATE`）覆盖 `working/src` 后快速还原。

## 背景

- 2026-12-02 21:19，ok-ap 自动更新到 **v0.7.0**（commit `9923ecf`），整目录覆盖 `working/src`。
- `working/` 下的本地改动全部丢失：角色实现被还原成 5 行占位类，`base_char.py` 从 566 行变回 256 行。
- 官方从 v0.6.0（`5a6310a`）到 v0.7.0 **没有修改** `src/char` 与 `src/combat`，所以覆盖纯属误伤。
- 本仓库是覆盖后从 WorkBuddy 文件历史重建的版本，已通过 `py_compile` 与 `import` 验证。
- 2026-12-03 23:04，ok-ap 又自动更新到 **v0.8.0**（commit `214b23a`），再次整目录覆盖。
  版本闸门按设计拦下（`[SKIP-RESTORE]`），人工核对兼容后加入白名单并还原，见下方「v0.8.0 兼容核对」。

## 内容

| 文件 | 行数 | 说明 |
|---|---|---|
| `src/char/base_char.py` | 585 | 技能确认/重按、tap/hold/guard/dodge、CD 反推、元素印记 |
| `src/char/shalle.py` | 48 | 夏儿：主 C 站场，E→0.7s→3.6s 重击→R/Q→8A |
| `src/char/abby.py` | 96 | 阿比：破盾手，E→2.5s 重击→R/Q→12A→3.5s 重击，狂暴 MUST |
| `src/char/anais.py` | 51 | 艾妮丝：纯辅助，E（确认）→有光印记才 R→Q，不占场平 A |
| `src/combat/combat.py` | 634 | combo_lock、break/fury 判定、allies_acted_since、切人确认、acquire_target |
| `src/combat/combat_state.py` | 101 | 槽位状态、HUD 读取 |
| `src/combat/default_scheduler.py` | 363 | 破盾窗口、破盾连击、黄闪格挡链、红闪闪避、站场保 E、入场协技优先 |
| `src/combat/activity.py` | 新增 | 本地新增文件，官方无 |
| `src/combat/frame_recorder.py` | 新增 | 本地新增文件，官方无 |
| `src/image/combat_hud.py` | 270 | BossState、盾徽提示、assist_ready、_debug_shield |
| `src/image/attack_flash.py` | 新增 | 本地新增文件，官方无 |
| `patches/ok_ap_autopatch.py` | 整文件还原 + 字符串补丁，位于 `python/Lib/site-packages/` |
| `patches/sitecustomize.py` | 解释器启动钩子，调用补丁器 |
| `deploy.py` | 一键部署：把 `src/` 与 `patches/` 装到 ok-ap 目录 |

官方原版 4 个角色（涂山小玉 / 末音 / 米蒂 / 米砂）未改动，不在本仓库内。

## 改代码的正确流程（重要）

自动还原启用后，**直接改 `working/src` 会被下一次解释器启动覆盖回去**
（已经踩过：改完 `py_compile` 一跑，三个文件立刻被 payload 的老版本还原）。
真源只有两处：本仓库的 `src/` 与 `site-packages/ok_ap_restore_payload/src/`。

```bash
# 1. 改仓库里的 src/（权威副本）
# 2. 部署到 ok-ap（同时更新 payload 与补丁器）
python deploy.py
# 3. 跑回归测试
cd "<ok-ap working>" && ../python/python.exe -m unittest discover -s tests -v
# 4. 重启 ok-ap
```

`tests/test_combat_patches.py` 用假 Combat/Task 驱动，不需要开游戏，覆盖：
艾妮丝 E→R 顺序、破盾补刀段数、HUD 被遮挡时平 A 不卡死。

## 2026-12-03 修复记录

| 现象 | 根因 | 修改 |
|---|---|---|
| 切艾妮丝后直接放 R、没有 E | `cast_skill("e")` 默认模式「发键即算成功」，切入动画吃掉 E 时仍回报成功，`has_mark` 误判 → R 白放 | `Anais` 改用 `require_confirm=True` + `settle=0.45`；`cast_skill` 新增 `settle` 参数（确认后等演出收招） |
| F 破盾后不补平 A | 破解分支只发一记 0.05s 短点击，等于让掉 ×150% 失衡窗口 | 新增 `_break_follow_up()`：按平 A 节奏连点 4 下（窗口不足 1.6s 时 2 下），整段在 `combo_lock` 内，`_burst_running` 防帧钩子重入 |
| 角色站原地不动作 | `action_frames` 只交付「HUD 确认当前角色」的帧，首领演出/星决技遮住队伍栏时，平 A 与蓄力拿不到帧，直接空转等待 | `action_frames(..., require_hud=False)`：`normal_attack` / `wait_action` 在 HUD 不可见时继续发输入；读技能图标仍要求 HUD |
| 平 A 节奏偏慢（0.165s → 0.25s/拍） | 每 0.25s 存一张 4K JPEG（40~80ms/张），是主循环最大单项开销 | `RECORD_COMBAT_FRAMES = False`，需要重新标定闪避阈值时再打开 |

## 还原方法

### 常规：自动还原（已配置）

装好一次后，**每次 ok-ap 启动**都会自动把本地版写回 `working/src`，无需手动操作。

机制：
- payload 放在 `python/Lib/site-packages/ok_ap_restore_payload/src/...`，**不在 `working/` 下**，官方更新覆盖不到。
- `sitecustomize.py` 在解释器启动时调用 `ok_ap_autopatch.install(working)`：
  1. 读 `app.json` 的 `current_version`，命中 `_RESTORE_BASELINE`（当前 `v0.7.0` / `v0.8.0`）才还原；
  2. 逐个比对 11 个文件，内容不同才写盘（幂等，不会每次改 mtime 触发重编译）；
  3. 覆盖前把官方原版快照到 `working/logs/okap-restore-upstream/<时间戳>/`；
  4. 再跑 v1 的 5 条字符串补丁（锚点找不到就跳过）。
- 日志在 `working/logs/ok-ap-autopatch.log`，关键字 `[RESTORE]` / `[SKIP-RESTORE]`。

官方发了新版本时会自动**停止还原**并记录
`[SKIP-RESTORE] app version='vX.Y.Z' not in baseline`。确认本地逻辑在新版跑得通后，
把版本号加进 `ok_ap_autopatch.py` 的 `_RESTORE_BASELINE` 即可。
临时强制还原可用环境变量 `OKAP_FORCE_RESTORE=1`。

### v0.8.0 兼容核对（2026-12-03）

官方 v0.8.0（`214b23a`）新增路径管理与刷闪（#108），对战斗相关只动了两处：

| 官方变动 | 影响 | 处理 |
|---|---|---|
| `src/combat/combat.py` 新增 `acquire_target()`（中键索敌） | `src/route/shiny_scheduler.py:72` 的 `ShinyRouteCombat` 继承 `Combat` 并调用它，直接覆盖回旧版会 `AttributeError`，刷闪直接崩 | 已把该方法同步进 payload 的 `combat.py`（629 → 634 行） |
| `commission_daily_task.py` 重写体力读取 + 新增开箱结算页选倍数 | 官方 `_read_power` 用正则 `\d+/\d+`，比本地 power OCR 补丁更完整；结算页是新功能 | 该文件本来就不在还原列表，保持官方版；power OCR 补丁已自然 SKIP |
| `src/char/*` | 完全未改动 | 直接还原 |
| `src/patches/cascade_dropdown_patch.py` 新增 | 官方自带，与本地补丁器无关 | 不处理 |

还原后 `Combat.acquire_target` / `ShinyRouteCombat` / `import src.route.shiny_scheduler`
全部通过，`tests/` 7 个用例仍全过。**注意 `src/route` 是 v0.8.0 新增模块，
每次官方改战斗基类都要重新核对它的调用点。**

### 全量重装后：重新部署

ok-ap 被重装、或 `site-packages` 被清空时，payload 也没了，需要重新安装一次：

```bash
python deploy.py
# 或指定应用目录
python deploy.py "D:/other/path/ok-ap/data/apps/ok-ap"
```

`deploy.py` 会写 payload（11 个文件）+ `ok_ap_autopatch.py` + `sitecustomize.py`，
被覆盖的旧文件留 `.bak-<时间戳>`。

### 手动还原（兜底）

关闭 ok-ap，把 `src/char/`、`src/combat/`、`src/image/` 下对应文件复制回
`working/src/` 对应目录（含官方更新会删掉的 `activity.py` / `frame_recorder.py` /
`attack_flash.py`），再启动。

验证：

```bash
cd "C:/Game-OneDragon/ok-ap/data/apps/ok-ap/working"
"../python/python.exe" -m py_compile \
  src/char/base_char.py src/char/shalle.py src/char/abby.py src/char/anais.py \
  src/combat/combat.py src/combat/combat_state.py src/combat/default_scheduler.py \
  src/combat/activity.py src/combat/frame_recorder.py \
  src/image/combat_hud.py src/image/attack_flash.py
```

## 重要耦合

`default_scheduler.py` 顶部直接导入 `Anais` 和 `Shalle`，`field_holder()` / `choose_opener()` 也依赖这两个类。
**不要单独删除或还原 `shalle.py` / `anais.py`**，否则调度器会 ImportError。

## 注入器现状

`patches/sitecustomize.py` 在每次 Python 解释器启动时调用 `ok_ap_autopatch.install(working)`。

补丁器 v2 分两层：

**A. 整文件还原**（新增，真正解决覆盖问题）

11 个文件从 `ok_ap_restore_payload` 写回 `working/src`，带版本闸门、幂等比对、
上游快照。见上文「还原方法」。

**B. 字符串补丁**（v1 遗留，逐条独立判断）

| 补丁 | 官方 v0.7.0 状态 | 实测结果 |
|---|---|---|
| `any()` TypeError | 已改为 `if self.handle_login() or ...` | `anchor count=0` 跳过 |
| `start_journey` ×3 | 官方仍无「开始旅程」处理 | 正常应用 |
| power OCR 框 + 遍历 | 官方已上移框位，但不遍历 | `anchor count=0` 跳过 |

所以现在每次启动日志里通常是 `restored 0 file(s), applied 0 patch(es)`，
只有在更新覆盖后才出现 `restored 11 file(s)`。

## 已知风险

- 版本闸门是硬编码白名单：官方升级后不会自动跟进，**需要人工确认兼容性后再加版本号**。
  这是刻意的——盲目还原到接口不兼容的新版上，结果比不还原更糟（ImportError、静默错招）。
- 若官方重构了 `src/combat` 的公开接口（`Combat` / `META` / 调度器钩子），
  即使版本号加进白名单也可能出错，必须先在游戏里实测一场。
- payload 与仓库 `src/` 需保持一致，改动后跑 `deploy.py` 同步到 site-packages。
