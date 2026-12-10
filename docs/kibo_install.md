# 奇波好伙伴 · 安装与「更新后自动补回」

> 玩法、算法、参数见 `docs/kibo_pair.md`；本文只讲**怎么装**、**为什么会被官方更新冲掉**、**怎么让它自己长回来**。

## 1. 一条命令

```bash
python tools/install_kibo.py            # 自动找运行目录（当前是 okap-god 那份）
python tools/install_kibo.py --dry-run  # 只看会改什么
python tools/install_kibo.py --repair   # 不重建 payload，只补一遍 working
python tools/install_kibo.py --no-hook  # 只装这一次，不要自动补回
```

装完**必须重启 ok-ap**：Python 早已把旧模块加载进内存，改文件不影响运行中的进程。

## 2. 官方更新到底冲掉了什么（实测）

2026-12-10 22:38 装进 v0.10.1 → 23:58 okap 自动升到 v0.10.2。升级后：

| 对象 | 结果 |
|---|---|
| `src/image/kibo_pair_*.py`、`src/tasks/trigger/auto_kibo_pair_task.py`、`assets/kibo_pair/` | **还在**（官方更新不删私有文件，只覆盖同名文件） |
| `src/tasks/trigger/auto_minigame_task.py` | **被整份覆盖**，五条接入锚点全没了 → `grep 奇波` 为 0 |
| `configs/AutoMinigameTask.json` | **被整份覆盖**，`奇波好伙伴` 与 30 个 `_*` 键全没了 |

所以现象是：文件躺在目录里，但面板「自动小游戏」只剩祖赞卡之梯、音游、宝箱开锁，
调度分支也不会再进奇波——功能等于消失。

## 3. 现在的结构：payload + 启动钩子

```
python/Lib/site-packages/
├─ kibo_payload/                 ← 官方更新只覆盖 working/，这份能长期存活
│   ├─ src/image/kibo_pair_detector.py
│   ├─ src/image/kibo_pair_solver.py
│   ├─ src/tasks/trigger/auto_kibo_pair_task.py
│   ├─ assets/kibo_pair/*.png    ← 28 张
│   ├─ anchors.json              ← 五条锚点（从 patches/ok_ap_autopatch.py 导出）
│   ├─ defaults.json             ← 30 个参数默认值（从任务类导出，不手抄）
│   └─ kibo_autopatch.py
├─ kibo_autopatch.py             ← 补装实现
└─ sitecustomize.py              ← 解释器启动钩子
```

`sitecustomize.py` 每次 ok-ap 启动时被 Python 自动加载，做一次**极轻量预检**：

1. 三个 py 与 payload 逐字节比对、模板是否齐；
2. 调度文件里有没有 `奇波好伙伴` 这个标记；
3. 配置里有没有玩法开关。

三样都齐 → 立刻返回（几个 stat + 读 80KB，毫秒级）；有不齐的 → 自动补文件、
补锚点、补配置键，写一行日志到 `working/logs/kibo_autopatch.log`。
全流程逐条 try/except，**失败也绝不影响 ok-ap 启动**。

刻意不碰战斗覆盖层（`combat/*`、`char/*`）：v0.10.x 官方 `Combat.__init__` 带
`flash_settings`，回放仓库里那份老实现会直接 TypeError。奇波是纯新增 + 五条锚点，只有它安全。

## 4. 装了什么

| 类别 | 内容 |
|---|---|
| 新增文件 | `src/image/kibo_pair_detector.py`、`src/image/kibo_pair_solver.py`、`src/tasks/trigger/auto_kibo_pair_task.py` |
| 模板 | `assets/kibo_pair/` 28 个 png（`type_00`~`type_26` + `_contact.png`） |
| 字符串补丁 | `auto_minigame_task.py` 五处：import、类与 `games` 元组、`_init_kibo_pair()`、运行分支、描述文案 |
| 配置 | `configs/AutoMinigameTask.json` 补 31 键（开关 + 30 个参数），**已有值一律不动** |

## 5. 验证

| 项 | 结果 |
|---|---|
| 锚点兼容 | v0.10.1、v0.10.2 各核对一遍，五条**全部命中**（结构没变） |
| 编译 | 四个文件 `py_compile` 通过 |
| 真解释器 | `from src.tasks.trigger.auto_minigame_task import AutoMinigameTask` 成功，`games` 含「奇波好伙伴」 |
| 已安装副本跑样本 | 满盘 52 张 / 8 类 / 未知 0 / 可排 26 对；残局 8 张 4 对；末 2 张 1 对 |
| 单测 | 仓库 70 例全过（用新安装这个解释器跑） |
| **模拟官方更新** | 用 `.okap-orig-v0.10.2` 把调度文件还原成官方版、删掉 5 个配置键 → 下次解释器启动时钩子自动补回（日志 `00:04:08 [CONFIG] 补 5 个键 === 自动补装完成：5 处改动 ===`） |
| 幂等 | 重跑安装器 0 改动 |

环境：Python 3.12.10 / cv2 4.12.0 / numpy 2.2.6，无新增依赖。

## 6. 回退

- 官方调度文件按版本各留一份：`auto_minigame_task.py.okap-orig-<版本>`（`v0.10.1`、`v0.10.2` 各一份）
- 整体卸载：删三个 kibo 文件 + `assets/kibo_pair/` + `site-packages/kibo_payload/` +
  `site-packages/kibo_autopatch.py` + `site-packages/sitecustomize.py`，
  把对应版本的 `.okap-orig-<版本>` 覆盖回去，再从配置里删 `奇波好伙伴` 与 `_*` 键

## 7. 注意

- **运行中别改「自动小游戏」面板里的设置**：框架在 UI 改值时会拿进程内存里的旧 dict 写回 json，
  会把补的键冲掉。真冲掉了重启一次即可（钩子会补）。
- **锚点对不上时不会乱改**：日志里会出现 `[SKIP] ...：锚点命中 N 处`，说明官方改了调度文件结构，
  需要按新结构更新 `patches/ok_ap_autopatch.py` 里的锚点，再跑一次安装器。
- `sitecustomize.py` 是 ok-ap 这个解释器专用的：官方更新只覆盖 `working/`，不会删它；
  但如果整个 `python/` 目录被替换，钩子和 payload 都会没了，需要重跑安装器。

## 8. 还没真机验证的

- v0.10.2 里进「奇波好伙伴」的 OCR 锚点位置（左上标题、右下「剩余奇波」）是否仍准
- 重置按钮比例（`0.821 / 0.491`）在新界面上是否仍对
- 棋盘是否仍 10×8、是否仍允许绕外圈
