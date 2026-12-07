# 变更记录

本仓库保存 ok-ap 的**本地覆盖层**。官方每次发版都可能重写 `src/`，一旦覆盖，
本地战斗逻辑会静默失效（版本闸门拒绝还原时日志里有 `[SKIP-RESTORE]`）。
这里按时间倒序记录每次改了什么、为什么改、官方覆盖后怎么恢复。

格式：`日期 · 提交 · 触发版本 · 改动文件`

---

## 2026-12-07 · 兼容官方 v0.9.3（修大世界 boss 提前脱战）

**经过**：官方 v0.9.3 于 12-06 22:20 自动更新，闸门照例拦（`restored 0`），
`working/src` 25 个文件是官方版。v0.9.3 恰好改的是我们**覆盖中的两个核心文件**。

**① `BOSS_BAR_WIDTH` 又是「官方 import 我们符号」的坑**
`src/route/shiny_scheduler.py` 现在写的是
`from src.image.combat_hud import BOSS_BAR_WIDTH, battle_visible, boss_health_width`。
我们那份 338 行 `combat_hud.py` 没这个常量 → 直接还原就 `ImportError` 启动崩。
（连续第二天：v0.9.2 是 `boss_health_width` / `on_foot_attack_visible`，v0.9.3 是 `BOSS_BAR_WIDTH`。
**以后每次 diff 都要专门扫「官方 import 我方被覆盖文件的符号」这一项。**）

**② `combat_hud.py` 338 → 357 行**（检测侧加固）
- 新增 `BOSS_BAR_WIDTH = 610`；
- `_boss_bar` 改用 `_bar_edge_coverage()`：整条边用**同一对扫描行**比较，不再逐列各挑
  亮暗像素（草地纹理会被拼成假横线）；
- `battle_visible` 把 `_boss_bar is not None` 纳入判据：残血 boss 红条只剩几像素、
  扣血闪光还会盖住它，只靠 `_has_enemy_bar` 会误判「战斗结束」。

**③ `combat.py` 654 → 775 行**（脱战 / 切人判据）
- 类常量 `HUD_HIDE_TIMEOUT = 6.0`、`COMBAT_EXIT_DELAY = 0.8`；
- 新增 `_record_battle_hud()`，统一记录「最后一次看到战斗界面」；
- `detect_in_combat`：改读 `team_state` 的**槽位数量**，`count < len(self.chars)` 时不续期；
  队伍栏恢复后从 `_exit_check_since` 起算 0.8s 才确认脱战；
- `switch_to`：超时按「HUD 可见的实际时间」扣（`remaining` / `visible_since`），
  总等待封顶 `switch_char_time_out + HUD_HIDE_TIMEOUT`。
- **保留本地独有的 `search_enemy`（转视角找怪）**，官方没有这段，不能整段替换。

**不影响的**：`map_mixin.py` 官方 +55 行（pan 重试 + opencc 繁简转换），不在覆盖范围；
实测应用解释器内 `opencc` / `src.image.stability` / `map_mixin` 均正常导入，雷达两功能不受影响。

**验证**：还原 24 文件、二次幂等；`check_state` 31/31 一致；unittest 7 passed；
冒烟 import 14 个模块全通；断言 `BOSS_BAR_WIDTH=610`、两个新常量、`_record_battle_hud`、
`search_enemy` 保留、脱战判据含槽位数量 + `_exit_check_since`。

**待实机确认**：大世界打 boss 不再提前脱战；演出期间切人不卡死。

---

## 2026-12-06 · 修「入战头像读成默认 → 一直切人原地不动」

**现象**：13:52 之后日志全是
`scheduler switch: BaseChar -> BaseChar at t=8.11s/8.69s/9.30s...`，每隔 0.6s
换一次人，场上没有任何 `tap_attack` / `skill` 输出，人站着不动。

**根因链**：
1. 13:52:38 `failed switch chars Abby -> Shalle`（换场景后游戏 5s 内吞按键）→
   `switch_to` 超时直接 `raise_not_in_combat` → 整场战斗作废重来。
2. 重入战那一帧正落在切人/加载过渡上，队伍栏边框还在、头像半透明，第 2/3 槽位
   匹配不到模板 → 降级成 `BaseChar`（`info_set Chars 夏儿, 默认, 默认`）。
3. `BaseChar.get_switch_priority` 恒返回 `NORMAL`，两个这样的槽位互相当候选，
   调度器每 0.6s（`switch_cd`）切一次，且 `BaseChar` 没有技能数据、读不到图标，
   `cast_rotation` 全是空转 —— 于是「一直切人、不攻击」。

**改动**：
- `src/combat/combat.py`
  - `load_chars` 改走新的 `read_team()`：读到「默认」槽位时最多重取
    `TEAM_READ_WINDOW=1.2s`（每 0.12s 一帧），取相似度最好的一帧；过渡帧触发的
    `CombatTeamError`（含官方「三名均为默认」校验）等下一帧再看，真缺人仍照抛。
  - 新增 `recall_team()`：仍读不全时，用 300s 内上一场**读全过**的队伍名回填
    （方案点名角色 `char_overrides` 时不做回填，保持严格报错）。
  - `switch_to` 超时不再立刻脱战：连续 `SWITCH_TIMEOUT_LIMIT=3` 次才抛，
    单次只 warning 并留在当前角色继续输出（换场景/加载吞键很常见）。
- `src/char/base_char.py`：新增 `is_unknown`（`char_name == BaseChar`）；
  `do_perform` 对未绑定槽位直接 `tap_attack()`，不再空转三连。
- `src/combat/default_scheduler.py`：`choose_switch_target` 过滤 `is_unknown`
  的槽位，站场兜底也不再指向未绑定槽位。

**验证**：`py_compile`；unittest 7/7；`default_scheduler` stub 验证
（当前=未知 → 切回夏儿；当前=夏儿 → 不切）；`recall_team` stub 验证
（`BaseChar,BaseChar` → `Anais,Abby`）；`deploy.py` → `restore` 后 working 与
payload 一致。

**注意**：需完全退出并重启 ok-ap 才生效。

---

## 2026-12-06 · 修「雷达狩猎」跑完后再运行一直「排队中」

**现象**：命中精灵自动结束、或全跑完正常结束后，点停止再点运行，状态一直挂
「排队中」，不执行也不报错，只有重启 ok-ap 才恢复。

**根因**：`_scan_area()` 命中后 `raise FinishedException`。框架
`ok/task/TaskExecutor.py` 的 `execute()` 对它只会 `break` 出主循环再
`destroy()`（12:50:52 日志：`FinishedException, breaking` → `Executor destroy`），
而 `destroy()` 会清空 `onetime_tasks`、执行器线程随之结束；重建只在 `start()` 里
`if self.thread is None` 时才发生 —— 线程对象还在但线程已死，后续运行只会
`enqueue` 一个永远没人消费的任务，界面就是「排队中」。此外该分支不调
`task.disable()`，`enabled` 一直为 True，所以状态胶囊显示排队而不是空闲。

**改动**：`src/tasks/onetime/radar_hunt_task.py`
- 新增内部异常 `_HuntStop`，命中后抛它；`run()` 捕获后正常 `return`，走框架
  `task.disable()` + `task_done` 的正常收尾路径，执行器线程存活，可反复运行。
- 三处 `except (TaskDisabledException, FinishedException): raise` 改为
  `(TaskDisabledException, _HuntStop)`，避免新异常被 `except Exception` 吞掉当成单点失败。
- 移除 `FinishedException` 的 import。

**验证**：`py_compile` + ok-ap 解释器内导入 `RadarHuntTask`/`_HuntStop` 正常；
`deploy.py` → `restore: 1`、`apply: 0`（幂等）。

**注意**：修复需重启 ok-ap 才生效（旧模块已在进程里）。

---


## 2026-12-06 · 兼容官方 v0.9.1 / v0.9.2（闸门拦了两版，战斗层一度全是官方版）

**经过**：v0.9.1 于 12-05 22:32、v0.9.2 于 12-06 11:36 自动更新。两版都不在
`_RESTORE_BASELINE` 里，闸门按设计拒绝还原，`working/src/` 从 12-05 22:38 起
一直是官方战斗层（base_char 256 / combat 477 / combat_hud 178 / default_scheduler 78），
期间跑的委托、战斗全部用的是官方逻辑。**用户配置没丢**：`configs/*.json`、
`user_data/char`（8 张角色截图 + bindings.json）、`user_data/route`（2 条路线）
mtime 都在 12-04 之前，官方只往配置里新增了字段（自动冲刺切人延迟、路线队列）。

**关键坑（差点导入即崩）**：官方 v0.9.2 给 `src/image/combat_hud.py` 加了两个函数，
调用方却是我们**不覆盖**的官方模块：

| 新符号 | 调用方（官方，保持官方版） |
|---|---|
| `on_foot_attack_visible` | `src/route/navigation.py:21,357` |
| `boss_health_width` | `src/route/shiny_scheduler.py:5,35` |

直接还原旧的 299 行 `combat_hud.py` → 这两个模块 `ImportError`，启动即崩。
所以先补函数再放行版本。

**改动**：
- `src/image/combat_hud.py` 299 → 338 行：补 `on_foot_attack_visible`；把血条识别
  抽成 `_boss_bar()`，新增 `boss_health_width()`；`read_boss_state` 改用它，
  保留本地语义（帧无效时清空 `_shield_recent`、血条失配时仍跑 F 提示检测）。
- `src/combat/combat.py` 649 → 654 行：`validate_team` 开头补官方 v0.9.1 的
  「三名角色均为默认则中断」校验。
- `patches/ok_ap_autopatch.py`：`_RESTORE_BASELINE` 加 `v0.9.1`、`v0.9.2`。
- `tools/local_baseline.json`：`--write` 刷新。

**验证**：`deploy.py` 写入 31 文件 → 手动跑 `install()` 还原 24 文件、二次幂等（0）；
`check_state.py` 30/30 一致；`python.exe -m unittest` 7 passed；
冒烟 import `route.navigation` / `route.shiny_scheduler` / `combat.registry` /
`combat.meta` / 三个 gui / 两个雷达任务 全部 ok。

**注意**：官方 v0.9.0→v0.9.2 对覆盖面只动了 `combat.py`（+6）和 `combat_hud.py`（+32），
`src/char/*` 零改动；`claim_daily_task` / `run_route_task` / `route/*` 的改动不在覆盖范围。
下次官方发版仍需先 `git diff` 这两个文件再放行。

---

## 2026-12-05 · 修「雷达狩猎」两个致命 bug（一张截图都没写出去）

**现象**：`samples/radar_hunt/` 下 4 个运行目录全是空的，日志里每个点都是
`RuntimeError: 写入失败 ... [Errno 2] No such file or directory`，最后还打出
「所有大地图都扫完了，没有发现特殊标记」并把 `state.json` 置成 `done=true`。

**原因 1**：`_grab()` 直接调父类 `_save_shot()`，而父类只在 `_capture()` 里才
`area_dir.mkdir()`。新任务绕过了 `_capture()`，`<运行目录>/弗利斯城邦/` 这个
子目录从没被创建，中文路径写盘必然 Errno 2。→ `_grab()` 开头补 `mkdir`。

**原因 2**：截图失败走 `continue`，和"该点无标记"无法区分。结果 33 个点全失败，
却把弗利斯城邦记成「已清空」并 `done=true`，当天再点任务直接提示"已完成"。
→ `_scan_area()` 改为返回 `(成功点数, 截图失败数)`：
- 有截图失败 → 该大地图不记清空，`done` 保持 false，下次启动重跑；
- 一个点都没成功（传送全失败）→ 同样不记清空；
- 只有"全部点都成功截图且都无标记"才记 clean，全部大地图 clean 才 `done`。

**已处理**：把误写成 `done=true / clean_areas=["弗利斯城邦"]` 的 `state.json`
重置为空状态。

---

## 2026-12-05 · 新增「雷达狩猎」任务：逐点扫描 + 命中即暂停通知

**背景**：采样任务是「先全拍完、事后离线扫」，跑完 38 个点要 12 分钟，而且
屏幕上的标记可能属于别的地图/远处，事后只能人工挑。改成边扫边判：
传送 -> 按 V -> 抓一帧 -> 立即模板匹配 -> 该点没有就下一个点。

**新增文件**：`src/tasks/onetime/radar_hunt_task.py`（`RadarHuntTask`，继承
`RadarSampleTask` 复用传送与抓帧）。`deploy.py` 与 `_RESTORE_FILES` 都已登记，
`config.py` 的注册补丁新增一条 `RadarHuntTask`。

**流程**：

| 情况 | 动作 |
|---|---|
| 该点无标记 | 记一行日志（含最高分与 V 后实际延迟），下一个点 |
| 该点有标记 | 存图 + 画框版 `_hit.jpg`、写断点、ESC 暂停、响 4 声、通知，任务结束 |
| 一个大地图跑完仍无标记 | 记为「已清空」写进 `state.json`，换下一个大地图 |
| 所有大地图都清空 | `done=true`，下次启动直接提示，不再空跑 |

**续跑规则**（`<存档根>/state.json`，跨日自动重置）：

- 上次在弗利斯城邦命中 -> 这次从弗利斯城邦第一个点重跑（新芽山谷已清空，跳过）；
- 弗利斯城邦这轮仍无标记 -> 收尾，不再回头；
- 「重置进度」「忽略已清空记录」可强制全部重来。

**识别参数**（与离线扫描一致，只是砍了尺度档数）：

- `radar_icon_full` 0.80 / `radar_icon_flash` 0.86 / `radar_icon` 0.82；
- 尺度固定 `[0.45, 0.50, 0.55]`：1920 宽下真标记稳定 40px（模板 80px -> 0.50）；
  13 档全量扫描 2.8s/帧，3 档 1.2s/帧，实测 12 张样本结论完全一致；
- 欧氏去重 60px。

**通知**：`winsound.Beep` 四声 + `log_warning(notify=True)`；另留「通知Webhook」，
填企业微信/钉钉地址按 text 消息体发，填其它地址发扁平 JSON（ntfy、OneBot 网关等）。
WorkBuddy 自带的 QQ/微信通道只支持「从聊天窗口下发指令」，没有对外推送接口，
所以脚本侧不能直接往 QQ 发消息。

**验证**：7 张有标记样本命中数与人工核对一致（3/4/1/1/1/2/3/4），
5 张无标记样本最高分 0.684~0.779 全部低于阈值。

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
