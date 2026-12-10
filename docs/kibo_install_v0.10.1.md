# 奇波好伙伴 · 迁移到 ok-ap v0.10.1 记录

> 2026-12-10 22:38 完成。本文记的是「重装后怎么把奇波玩法装进新安装」以及为什么这么做，
> 不是玩法说明——玩法、算法、参数看 `docs/kibo_pair.md`。

## 1. 背景

- 旧安装 `AzurPromilia/ok-ap/data/apps/ok-ap/` 被卸载：`working/main.py`、`python/python.exe`
  都被删掉，只剩文件残骸，跑不起来了。
- 新安装落在 `AzurPromilia/okap-god/ok-ap/`，官方版本 **v0.10.1**，是干净的一份，没有任何私有文件。
- 奇波代码在开发仓库 `okap-combat-local` 里完好；另外旧运行目录里还留着一份**比仓库新**的改动
  （高分辨率缩放归一、补两类模板、无解重读、未知帧存档），已先回收提交为 `35482f6`，
  再拿仓库这份装进新安装。

## 2. 迁移目标与内容

装到：`AzurPromilia/okap-god/ok-ap/data/apps/ok-ap/working/`

| 类别 | 内容 |
|---|---|
| 新增文件 | `src/image/kibo_pair_detector.py`、`src/image/kibo_pair_solver.py`、`src/tasks/trigger/auto_kibo_pair_task.py` |
| 新增模板 | `assets/kibo_pair/` 共 28 个 png（`type_00`~`type_26` + `_contact.png`） |
| 字符串补丁 | `src/tasks/trigger/auto_minigame_task.py` 五处：import、类与 `games` 元组、`_init_kibo_pair()`、运行分支、描述文案 |
| 配置 | `configs/AutoMinigameTask.json` 补 31 个键（`奇波好伙伴` 开关 + 30 个 `_*` 参数），**不覆盖任何已存值** |

官方文件一个都没改语义：只在调度类里多了「第四个玩法」的接入点，其余三个玩法原样。

## 3. 为什么不走 `patches/ok_ap_autopatch.py` 的一键还原

那份 autopatch 的 `_RESTORE_FILES` 里还带着 `combat/*` 和 20 个 `char/*`，整包回放会直接崩：

- v0.10.1 官方 `auto_combat_task.py` 给 `Combat(...)` 传 `flash_settings`，我们那份
  `Combat.__init__` 不接受这个参数 → **启动即 TypeError**；
- 官方 21 个 `char/*` 已经插件化成薄壳，回放老实体类会连带打回。

所以这次**只装奇波**（纯新增文件 + 五条锚点），战斗覆盖层保持官方原样。
补丁加载钩子 `sitecustomize.py` 也没装——奇波用不上它。

## 4. 操作方式

脚本：`tools/install_kibo.py`（幂等，官方每次更新把 `working/` 冲掉后重跑一遍即可）

```bash
# 自动找安装目录（当前认 okap-god 那份）
python tools/install_kibo.py

# 指定目录 / 只看不写
python tools/install_kibo.py --target "<安装目录>/data/apps/ok-ap/working"
python tools/install_kibo.py --dry-run
```

脚本做的事：校验目标 → 存快照 → 拷文件 → 打五条锚点（锚点命中数 ≠ 1 就 SKIP 并报出来，
不乱改）→ 补配置 → 打印摘要。

`--dry-run` 实测输出：`文件写入 31 / 已相同 0；锚点 5 条；配置 31 键`。
再跑一次：`文件写入 0 / 已相同 31；锚点 0 条；配置 0 键`（全 DONE，幂等）。

## 5. 验证结果

| 项 | 结果 |
|---|---|
| 语法编译 | 四个文件 `py_compile` 全过 |
| 五处锚点 | 全部落在正确位置（`games` 含「奇波好伙伴」、MRO 含 `KiboPairGameplayMixin`） |
| 真解释器导入 | `from src.tasks.trigger.auto_minigame_task import AutoMinigameTask` 成功，`hasattr(_play_kibo_pair)` 为真 |
| 真实样本识别（用**已安装副本**） | 满盘 52 张 / 8 类 / 未知 0 / 可排 26 对 / 110ms；残局 8 张 4 对；最后 2 张 1 对 |
| 接口核对 | `ocr(x=,y=,to_x=,to_y=,match=)`、`next_frame`、`draw_boxes`、`log_warning`、`click_at`、`active_time` 均在，`_can_input` 由宿主 `AutoMinigameTask` 提供 |
| 单测 | 仓库 70 例全过（用的就是新安装这个解释器） |
| 幂等 | 重跑 0 改动 |

环境：Python 3.12.10 / cv2 4.12.0 / numpy 2.2.6，无新增依赖。

## 6. 回退

- 每次安装前自动快照：`working/logs/kibo-install/<时间戳>/`（含三个 kibo 文件 + 改动前的调度文件）
- 官方调度文件另存一份 `src/tasks/trigger/auto_minigame_task.py.okap-orig`
- 整份撤销 = 删掉三个 kibo 文件 + `assets/kibo_pair/`，把 `.okap-orig` 覆盖回去，
  再从 `AutoMinigameTask.json` 删掉 `奇波好伙伴` 与 `_*` 键

## 7. 生效与注意

- **必须重启 ok-ap**：文件已改，但 Python 早把旧模块加载进内存了。
- **玩法开关**：进「自动小游戏」面板勾上「奇波好伙伴」；`_enabled` 仍是总开关。
- **运行中别改面板里的设置**：框架在 UI 改值时会写回 json，用的是进程内存里的旧 dict，
  会把这次补的键冲掉。真被冲掉了，重跑一次脚本就补回来（幂等）。
- **官方更新后**：`working/` 被整份覆盖，锚点与文件都会消失，重跑脚本即可；
  若日志里出现 `锚点命中 0 处`，说明官方改了调度文件的结构，需要按新结构补锚点。
- 首次进局看日志：出现 `一次排出 N 对（剩 M 张）` 就说明识别正常；
  若全是 `?`，看 `logs/kibo_shots/` 里的 `unknown` 存档图。

## 8. 还没真机验证的

- v0.10.1 里真实进入「奇波好伙伴」的判定（OCR 锚点区域位置是否变了）
- 重置按钮比例（0.821 / 0.491）在 v0.10.1 界面上是否还在同一位置
- 棋盘是否仍为 10×8、是否仍允许绕外圈
