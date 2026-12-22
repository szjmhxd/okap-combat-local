# okap-combat-local

ok-ap 本地自定义扩展归档：自动小游戏（奇波好伙伴）、战斗脚本与识别器、超级队列配置说明。  
**完整对话记录与重启资料见 [`docs/对话记录.md`](docs/对话记录.md)。**

> ok-ap 本地战斗逻辑备份。用于在 ok-ap 官方自动更新（`AUTO_UPDATE`）覆盖 `working/src` 后快速还原。

> **每次改了什么 → [CHANGELOG.md](CHANGELOG.md)**（按日期倒序，含改动原因、文件、官方覆盖后的处理方式）
>
> **官方更新后先体检**：`python tools/check_state.py`
> 会告诉你版本闸门是否放行、哪些文件被官方覆盖、最近一次还原的结果。

## 背景

- 2026-12-02 21:19，ok-ap 自动更新到 **v0.7.0**（commit `9923ecf`），整目录覆盖 `working/src`。
- `working/` 下的本地改动全部丢失：角色实现被还原成 5 行占位类，`base_char.py` 从 566 行变回 256 行。
- 官方从 v0.6.0（`5a6310a`）到 v0.7.0 **没有修改** `src/char` 与 `src/combat`，所以覆盖纯属误伤。
- 本仓库是覆盖后从 WorkBuddy 文件历史重建的版本，已通过 `py_compile` 与 `import` 验证。
- 2026-12-03 23:04，ok-ap 又自动更新到 **v0.8.0**（commit `214b23a`），再次整目录覆盖。
  版本闸门按设计拦下（`[SKIP-RESTORE]`），人工核对兼容后加入白名单并还原，见下方「v0.8.0 兼容核对」。
- 2026-12-05 02:02，更新到 **v0.9.0**（引入「战斗方案」，`Combat(task, META)` 改为 `Combat(task)`）。
  已适配并放行，本地 `combat.py` 现为 649 行，详见 CHANGELOG。

## 内容

| 文件 | 行数 | 说明 |
|---|---|---|
| `src/char/base_char.py` | 585 | 技能确认/重按、tap/hold/guard/dodge、CD 反推、元素印记 |
| `src/char/shalle.py` | 48 | 夏儿：主 C 站场，E→0.7s→3.6s 重击→R/Q→8A |
| `src/char/abby.py` | 96 | 阿比：破盾手，E→2.5s 重击→R/Q→12A→3.5s 重击，狂暴 MUST |
| `src/char/anais.py` | 51 | 艾妮丝：纯辅助，E（确认）→有光印记才 R→Q，不占场平 A |
| `src/combat/combat.py` | 649 | combo_lock、break/fury 判定、allies_acted_since、切人确认、acquire_target；v0.9.0 起 `meta` 可省略，按「战斗方案」加载 |
| `src/combat/combat_state.py` | 101 | 槽位状态、HUD 读取 |
| `src/combat/default_scheduler.py` | 363 | 破盾窗口、破盾连击、黄闪格挡链、红闪闪避、站场保 E、入场协技优先 |
| `src/combat/activity.py` | 新增 | 本地新增文件，官方无 |
| `src/combat/frame_recorder.py` | 新增 | 本地新增文件，官方无 |
| `src/image/combat_hud.py` | 299 | BossState、盾徽提示、assist_ready、_debug_shield；已并入 v0.8.1 血条双色带判定 |
| `src/image/attack_flash.py` | 新增 | 本地新增文件，官方无 |
| `src/tasks/onetime/radar_sample_task.py` | 312 | 私有工具：逐锚点传送 + 按 V 截图，产出雷达样本集（官方无此文件） |
| `src/image/kibo_pair_detector.py` | 新增 | 奇波好伙伴（连连看）视觉：底板定网格 + 模板匹配分类图案 |
| `src/image/kibo_pair_solver.py` | 新增 | 奇波好伙伴求解：≤2 折连通判定 + 整局贪心规划（纯标准库） |
| `src/tasks/trigger/auto_kibo_pair_task.py` | 新增 | 奇波好伙伴玩法：整局排完一口气点，每 5 对复核，无解才重置 |
| `assets/kibo_pair/` | 新增 | 28 张图案模板，运行时按相似度合并成 9 类 |
| `docs/kibo_pair.md` | 新增 | **实现声明**：方块标定/点击逻辑各自怎么实现、需要什么环境、性能要求 |
| `docs/kibo_install.md` | 新增 | **安装与自动补回**：一条命令装机；官方更新覆盖 `working/` 后由启动钩子补回 |
| `patches/ok_ap_autopatch.py` | 整文件还原 + 字符串补丁，位于 `python/Lib/site-packages/` |
| `patches/sitecustomize.py` | 解释器启动钩子，调用补丁器 |
| `deploy.py` | 一键部署：把 `src/` 与 `patches/` 装到 ok-ap 目录 |
| `tools/check_state.py` | 体检：版本闸门是否放行、哪些文件被官方覆盖 |
| `tools/scan_radar_samples.py` | 扫采样图，找出含特殊精灵标记的图片 |
| `tools/local_baseline.json` | 30 个文件的 sha256/行数快照，供体检比对 |

官方原版 4 个角色（涂山小玉 / 末音 / 米蒂 / 米砂）未改动，不在本仓库内。

## 角色数据（战斗定位与技能）

`data/heroes.json` 是 24 个角色的结构化快照：星级 / 属性 / 分类 / 阵营 / 种族 /
战斗定位标签 / 五个技能（普攻·星鸣技·星决技·星携技·星赐）的名称与完整描述。

`docs/heroes.md`（可读，按定位分组 + 每角色折叠技能表）和 `docs/heroes.xlsx`
（角色总表 / 技能明细 / 定位速查 三个 sheet）都由 `tools/heroes_export.py` 从 json 生成：

```bash
python tools/heroes_export.py           # 重新生成 md + xlsx
python tools/heroes_export.py --check   # 只校验 json（角色重复、技能槽位缺失等）
```

脚本纯标准库（含一个手写的 xlsx 写入器），不需要 openpyxl。

- 来源：biligame AP wiki「角色一览」+ 各角色页；抓取 2026-12-04，2026-12-11 复查仍是 24 人。
- 用途：写战斗方案前查「这个角色靠什么输出、破盾 / 增伤挂在哪个技能上」。
- 数值是页面默认展示的 **Lv.1** 值，满级数值要回原页拖等级滑块。
- 洛卿、源千代两页的「战斗定位」标签框 wiki 仍未填，第 5 技能名还是占位「被动技能1」。

## 奇波好伙伴（连连看式小游戏）

自动玩「自动小游戏 → 奇波好伙伴」。策略是**先算完再一口气点**：进盘截一帧 → 一次性排出整局的
消除顺序（边算边模拟移除）→ 按顺序连点，每 5 对复核一次，复核不过才重读重排。

- **怎么定位牌**：网格钉在木色底板上（底板尺寸按比例推首格与格距），不钉在牌上——牌会消失，
  底板不会；再用 HSV 判空 + 模板匹配认图案，认不准的标 `?` 不参与配对。
- **怎么算点哪两张**：≤2 折连通判定 + 按「折弯数、开放度」排序的整局贪心规划。
- **依赖**：只用 ok-ap 自带的 `cv2` / `numpy` / `pywin32`，无 GPU、无模型文件、不联网。
- **开销**：识别约 70ms/帧、规划约 90ms/局；一局 7 帧，合计 ≈0.7s 计算，单核 3% 左右。

完整说明（含实测数据、常量、限制）见 **[docs/kibo_pair.md](docs/kibo_pair.md)**。

## 雷达采样工具（私有采集脚本）

`src/tasks/onetime/radar_sample_task.py` 是独立于战斗层的采集工具，用途是给「按 V 显示的特殊精灵雷达图标」准备样本集与回归图。

**做什么**：按 `assets/map/*/map.json` 的锚点清单，逐个传送（默认只等 HUD 落地，不做坐标校验）、按 V 显现标记、在指定毫秒连拍、再按 V 关闭，然后跑下一个点。

**入口**：部署后重启 ok-ap，任务列表里出现「雷达采样」，点开即可运行；参数在任务面板里调。

**输出**（每次运行一个独立目录，开始时刻命名）：

```
samples/radar/
  ├─ 2026-12-05_10-48-19/                # 一次运行的产物
  │    ├─ manifest.json                  # 每点状态/耗时/文件列表，断点续跑依据
  │    ├─ 新芽山谷/
  │    │    ├─ 1000001_狼嚎平原·星脉节点_1.png
  │    │    └─ 1000001_狼嚎平原·星脉节点_2.png
  │    └─ 弗利斯城邦/ ...
  └─ 2026-12-05/                         # 早期按日期分目录的旧样本
```

同一次运行内才走「跳过已完成」；换个时机重跑会自动新建目录，不会被上一轮结果顶掉。
扫描脚本默认取最新目录，看全部历史加 `--all`。

存档目录默认指向本仓库 `samples/radar`（可在任务配置里改绝对路径）。**不要存 ok-ap 的 `screenshots/`**：框架启动时会清理该目录（超 300MB 清空、7 天前删除），样本会被误删。

**锚点规模**：全部 44 个（新芽山谷 20 / 弗利斯城邦 18 / 夏露露村 2 / 家园 4）。任务里的「锚点范围」可筛选：

| 档位 | 点数 | 说明 |
|---|---|---|
| 全部 | 44 | 含首领、幻域兽、委托点、家园路牌 |
| 仅星脉节点 | 10 | 主传送点 |
| 星脉＋简易节点 | 26 | 纯野外传送点，成功率最高 |
| 排除首领与委托 | 29 | 去掉 7 个 boss/2 个幻域兽/2 个委托点 |

**预期情况**：星脉节点与简易节点都能正常传送；家园 4 个是路牌（`home_roadsign`），需要站在路牌旁才出交互，从世界地图直接传送可能失败；首领/委托/幻域兽图标通常只有「追踪」没有「传送」，会抛 `WaypointLockedError`。失败点不会中断任务，会写进 manifest 的 `status=fail` 并从下一个点继续。

**V 的时序（关键）**：V 显现标记的窗口只有约 80~90ms，而 `self.sleep()` 走执行器时按 100ms 粒度检查退出事件，`sleep(0.085)` 实际会睡到 0.1 之后，正好错过窗口。所以抓图改成 `perf_counter()` + `next_frame()` 逐帧逼近目标时刻：

| 配置 | 默认 | 说明 |
|---|---|---|
| 按V后等待(秒) | 0.085 | 目标时刻，支持三位小数 |
| 多帧窗口(毫秒) | 0 | 设 60~80 则把 `[目标, 目标+窗口]` 内抓到的每帧都存下来，文件名带毫秒（如 `_1+112ms.png`），标定时机时用 |
| 落地校验坐标 | 关 | 关掉即走 `_teleport_fast`，跳过官方的 `get_player_position()`（再开一次地图读坐标再关），每点省 1~3 秒 |

实际抓到的延迟会写进日志和任务面板（`按V后 87 ms 抓图（目标 85 ms）`），可以据此微调。窗口模式每点会多出 2~4 张 4K 图（各约 12MB），只在标定时开，批量采集时归零。

**断点续跑**：`跳过已完成` 默认开启，同一次运行里已有 `_1.png` 的点直接跳过。换时机重拍不用删目录——关掉「每次运行单独目录」时才会复用旧目录，那时才需要手动清理。

**样本是否入库**：`samples/` 默认不进 git（88 张 1080p 截图约 150MB+，会让 clone 变得很慢）。要备份样本另行压缩归档；确实需要入库时再单独处理 LFS。


## 改代码的正确流程（重要）

自动还原启用后，**直接改 `working/src` 会被下一次解释器启动覆盖回去**
（已经踩过：改完 `py_compile` 一跑，三个文件立刻被 payload 的老版本还原）。
真源只有两处：本仓库的 `src/` 与 `site-packages/ok_ap_restore_payload/src/`。

```bash
# 1. 改仓库里的 src/（权威副本）
# 2. 部署到 ok-ap（同时更新 payload 与补丁器）
python deploy.py
# 3. 改过 src/ 就刷新文件快照，否则体检会误报「不一致」
python tools/check_state.py --write
# 4. 跑回归测试（合并树 = 官方 working/src + 本仓库覆盖层，必须用 ok-ap 自带 python）
<ok-ap python>/python.exe tools/run_tests.py
# 5. 重启 ok-ap，再确认体检通过
python tools/check_state.py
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
