# 战斗诊断日志 + 战斗截图（combat_diag）

给自动战斗补一份**可开关的破盾（F）诊断日志**和**按间隔截图**，用来回答
「这次为什么没按 F」。官方的 `Combat.try_break_shield` 是静默的（按了不吭声、
不按也不吭声），这份诊断把它变成可读的证据链。

> **加了几个文件？只有一个。** 不改官方源码、不改战斗方案、不碰创意工坊的信任摘要。
> 删除步骤见文末。

---

## 1. 加了什么

| 文件 | 作用 | 部署到 |
| --- | --- | --- |
| `ok_tasks/okap_combat_diag.py` | 全部逻辑：设置面板 + 诊断线程 + F 探针 + 截图 | `<安装目录>/working/ok_tasks/okap_combat_diag.py` |

当前安装目录：`C:/Game-OneDragon/AzurPromilia/okap-god/ok-ap/data/apps/ok-ap/working/`

为什么放在 `ok_tasks/` 而不是战斗方案里：

1. `ok_tasks/*.py` 是官方的自定义任务扩展点（`custom_tasks: True` 已开启），
   启动时自动扫描、自动出现在任务列表、自带设置面板，**零官方源码改动**。
2. 战斗方案目录（`user_data/combat/workshop-*/`）被创意工坊的**信任摘要**管着：
   往里加一个文件就会 `作品文件已更改，请重新查看源码后再确认信任`，方案直接加载失败。
   放在 `ok_tasks/` 就没有这个问题。
3. **删这一个文件 = 完全移除**，不需要还原任何东西。

---

## 2. 怎么用

**重启一次 ok-ap**（`ok_tasks` 只在启动时扫描一次），然后：

任务页 → **战斗诊断** → 设置。八个设置项**改完立即生效**，不用重启、
**也不需要启用这个任务**（它永远不进调度，`should_trigger/trigger/run` 恒为 False）。

| 设置项 | 默认 | 说明 |
| --- | --- | --- |
| `战斗诊断日志` | 开 | 盾窗开合 / 每次 F / 盾徽数值 → `logs/ok-script.log`，前缀 `[okap-diag]` |
| `战斗截图` | 开 | 按间隔把战斗帧存成 JPEG → `screenshots/combat/`，宽度/质量见下面两项，盾窗开启时另存盾徽 PNG |
| `日志间隔 (秒)` | 0.1 | 0.05 ~ 60，步进 0.05。为红闪/黄闪判断准备高频数据 |
| `截图间隔 (秒)` | 0.1 | 0.05 ~ 60，步进 0.05。**磁盘消耗 = 间隔 × 单张大小**，见 §4 已知边界 |
| `破盾兜底按F` | **关** | 官方漏判（`present=0`）时由诊断线程识别盾徽并补按 F，见 §3.1 |
| `截图保留场次` | 5 | 只保留最近 N 个截图目录，更早的自动删掉 |
| `截图宽度 (像素)` | **3840** | 截图最大宽度。源帧不超过它就**不缩放、存原分辨率**（4K 帧直出）；`0` = 永远原分辨率；调小可省磁盘 |
| `截图JPEG质量` | **95** | 50 ~ 100。越高越清晰、文件越大；识别小图标建议 ≥90 |

找日志：`grep "\[okap-diag\]" logs/ok-script.log`
（旧的按天滚动日志在 `logs/ok-script.YYYY-MM-DD.log`）

---

## 3. 日志怎么读

```
[okap-diag] 入战
[okap-diag] 盾窗 开 t=12.30s
[okap-diag] shield t=12.35s hit=1 hud=1 present=1 boss=1 broken=0 gold=0.56(≥0.23) bright=0.39(≥0.2) strokes=238(>177) gap=65(>14)
[okap-diag] F 按下 t=12.36s 距窗开=0.06s 距上次=0.36s hud=1 boss=1 broken=0
[okap-diag] 兜底按 F t=14.20s（官方判定未按，自行补按）
[okap-diag] 盾窗 闭 t=13.70s 持续=1.40s F=4 次 预期≈4.0 次
[okap-diag] 脱战，截图存于 ...\screenshots\combat\2026-12-11_00-15-30
```

字段含义：

- **`shield` 行（按 `日志间隔` 打，默认 0.1s，只在有东西可看时打）**
  - `hit`：官方 `_shield_prompt` 的最终判定（就是「按不按 F」的依据）
  - `hud`：`state.hud_visible`，官方按 F 的第一个前置条件
  - `present`：`state.boss.present`，**首领血条是否被识别到**。
    `present=0` 而 `hit=1` = 血条缺失导致官方短路（`read_boss_state` 在
    `_boss_bar=None` 时直接返回全 False，根本不跑 `_shield_prompt`）——
    这就是「盾徽亮着官方却不按 F」的根因
  - `boss`：`state.boss.can_break_shield`，官方按 F 的第二个前置条件
  - `gold / bright / strokes / gap`：盾徽窗口的四个原始数值，括号里是官方阈值。
    **哪项没过、差多少，一眼可见。**
- **`F 按下` 行**：每一次真实发键。`距上次` 正常应 ≈0.35s（官方节流）；
  `距窗开` 说明这次按得早晚。
- **`兜底按 F` 行**：`破盾兜底按F` 开启后，官方没按而诊断线程补按的记录。
- **`盾窗 闭` 行**：`F 次数` vs `预期≈持续/0.35`。**差得多 = 官方根本没按**，
  会额外打一行 `⚠ 一次都没按`。

### 3.1 兜底按 F（`破盾兜底按F`）

**先关着打一轮，看 `shield` 行确认 `present=0`（根因坐实），再打开。**

开启后，诊断线程每拍检查：战斗中 + `hud=1` + 官方判 `can_break_shield=0`
+ 本帧 `_shield_prompt`=真 + 距上次 F ≥0.35s → 补按一次 F，并打
`兜底按 F` 日志。要点：

- 识别**直接调官方 `_shield_prompt()`**，不另写一套阈值，官方改判定时自动跟随。
- 与官方**共用同一把 `input_lock` 和同一个 `_last_break_press` 节流时间戳**，
  两边不会互相抢、也不会在 0.35s 内重复按。
- 只在官方判 0 时才兜底：`present=1` 且官方正常按的情况下它一次都不会触发。

### 「F 没按下去」的四种典型结论

| 现象 | 结论 |
| --- | --- |
| `shield` 行 `hit=1` 但 `present=0 boss=0`，带 ⚠ | **首领血条缺失 → 官方短路**（本次要修的根因）→ 开 `破盾兜底按F` |
| 盾窗开了但 `F=0`（有 ⚠ 标记） | 官方判定没通过 → 看上一条 `shield` 行是哪项没过 |
| `shield` 行 `hit=1` 但 `present=1 boss=0`，带 ⚠ | `state.boss` 与当前帧不同步 / 已经 `broken`，是状态采集问题不是识别问题 |
| `shield` 行 `hud=0` 而 `gold/bright` 已达标 | HUD 检测没认出战斗界面 → 官方第一个前置条件就挂了 |
| `F 按下` 有记录、截图里也有 F 提示，但游戏没反应 | 键确实发出去了，是游戏侧没吃到（焦点/输入被抢） |

---

## 4. 实现要点（改代码前先看）

- **线程**：`on_create` 起一个守护线程 `okap-combat-diag`，0.05s 一拍
  （要比最小间隔 0.05s 更快才跟得上）；`on_destroy` 停线程。所有异常都被
  吞掉并计数，最多打 5 次堆栈，不会打断战斗。
- **F 探针**：找到 `trigger_tasks` 里的 `AutoCombatTask`，把它的 `send_key`
  换成包装函数，只在 `key.lower() == "f"` 时**入队**（探针跑在官方
  `input_lock` 里，禁止做重活），日志由监视线程异步打。停止时按
  「原来是不是实例属性」精确还原。
- **取帧**：只用 `executor.nullable_frame()` 的拷贝，**绝不触发新一次采集**，
  并用 `_last_frame_time` 判断帧是否过期（>2s 视为过期，跳过截图）。
- **盾徽数值**：镜像 `src/image/combat_hud.py::_shield_prompt` 的裁剪框与阈值
  （`gold≥0.23`、`bright≥0.20`、`strokes>177`、`gap>14`），但返回原始数字；
  `hit` 直接调用官方 `_shield_prompt()`，官方改阈值时判定仍然一致。
- **时钟**：日志里的 `t=` 用 `AutoCombatTask.active_time() - state.started_at`，
  和官方战斗日志同一时间轴（两者的暂停累计各自独立，不能混用本任务的时钟）。
- **截图**：`screenshots/combat/<YYYY-MM-DD_HH-MM-SS>/NNN_HHMMSS[_盾窗].jpg`，
  宽度由 `截图宽度` 控制（默认 3840 = 4K 原分辨率直出，只缩不放），
  JPEG 质量由 `截图JPEG质量` 控制（默认 q95）；分辨率/质量每次变化时打一行
  `截图分辨率：源帧 WxH → 保存 WxH` 日志；盾窗开启时额外存一张
  `NNN_盾徽.png`（`hud_crop` 裁剪，自动适配分辨率）。会话目录在**脱战后**才换新，
  `_prune` 只删 `screenshots/combat/` 下名字形如 `2026-12-11_00-15-30` 的目录。
- **兜底按 F**：跑在诊断线程里，识别用官方 `_shield_prompt(frame)`，
  按键走 `combat.input_lock` + `task.send_key("f")`，并把
  `combat._last_break_press` 一并更新——与官方 `Combat.try_break_shield`
  完全同源的节流，两边不会双按。开关默认关。
- **配置读取**：每拍读一次 `self.config`（GUI 改的就是这个 dict），因此
  开关和间隔**即时生效**；`verify_config` 只保留 `default_config` 里的键，
  所以键名必须同时出现在 `default_config`（本文件已如此）。

### 已知边界

- 只记 `task.send_key("f")`。闪避/格挡（`FlashDefenseMonitor`）走
  `executor.interaction` 直发，**不在这份日志里**。
- 只在 `state.active`（战斗中）采集；脱战后不截图、不算数值。
- 帧过期（>2s 没更新）时跳过截图并打一次 `⚠ 取不到新帧`。
- 磁盘消耗 ≈ 单张大小 ÷ 截图间隔。旧默认（1280 宽 q82 ≈ 160KB/张）在
  0.1s 间隔下 ≈ 160MB/场；**新默认（4K q95 ≈ 1.5~2.5MB/张）在 0.1s 间隔下
  ≈ 1GB/分钟**，只适合短场次采集。长时间挂机请把 `截图间隔` 调到 1s 以上，
  或把 `截图宽度` 调回 1280；`截图保留场次` 会在每场开始时自动清理超限的旧目录。

---

## 5. 重新部署 / 升级官方版本后

```bash
# 仓库 → 运行中的安装目录
cp ok_tasks/okap_combat_diag.py \
   "C:/Game-OneDragon/AzurPromilia/okap-god/ok-ap/data/apps/ok-ap/working/ok_tasks/"
```

然后**重启 ok-ap**（`ok_tasks` 只在启动时扫描；诊断页的 Reload tasks 只会重载
已注册的任务，扫不到新文件）。

官方升级会覆盖 `working/` 下的大部分文件，但 `ok_tasks/` 是用户目录，
升级后一般还在；丢了就重新 cp 一次。

---

## 6. 彻底删除（三步，无残留）

1. 删任务文件（这一步就已经移除了全部功能与设置面板）：

   ```bash
   rm "C:/Game-OneDragon/AzurPromilia/okap-god/ok-ap/data/apps/ok-ap/working/ok_tasks/okap_combat_diag.py"
   ```

2. 删运行期产物（可选，都是自动生成的）：

   ```bash
   rm -rf "C:/Game-OneDragon/AzurPromilia/okap-god/ok-ap/data/apps/ok-ap/working/screenshots/combat"
   rm -f  "C:/Game-OneDragon/AzurPromilia/okap-god/ok-ap/data/apps/ok-ap/working/configs/OkapCombatDiagTask.json"
   ```

3. 重启 ok-ap（任务列表里的「战斗诊断」消失即移除干净）。

日志行会留在 `logs/ok-script*.log` 里，属于历史记录，不需要也不能精确摘除；
要彻底清掉就删对应日期的 log 文件。

**没有其他要还原的东西**：官方源码、战斗方案（`workshop-4943a383-…/`）、
创意工坊信任摘要 `user_data/workshop/installed.json` 全程未改动。
