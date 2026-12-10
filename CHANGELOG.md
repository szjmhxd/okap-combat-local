# 变更记录

本仓库保存 ok-ap 的**本地覆盖层**。官方每次发版都可能重写 `src/`，一旦覆盖，
本地战斗逻辑会静默失效（版本闸门拒绝还原时日志里有 `[SKIP-RESTORE]`）。
这里按时间倒序记录每次改了什么、为什么改、官方覆盖后怎么恢复。

格式：`日期 · 提交 · 触发版本 · 改动文件`

---

## 2026-12-11 · 官方升 v0.10.2 冲掉接入点 → 做「更新后自动补回」钩子

**现象**（用户截图）：升到 v0.10.2 后，「自动小游戏」面板只剩祖赞卡之梯 / 音游 / 宝箱开锁，
没有奇波好伙伴；描述文案也退回官方原文。

**实测结论**：官方更新**只覆盖同名文件、不删私有新增**——

| 对象 | 升级后 |
|---|---|
| 三个 kibo py + `assets/kibo_pair/` | 还在（mtime 仍是 12-10 22:16） |
| `auto_minigame_task.py` | 整份覆盖，`grep 奇波` = 0，五条锚点全没 |
| `configs/AutoMinigameTask.json` | 整份覆盖，开关与 30 个参数键全没 |

v0.10.2 里五条锚点仍**全部原样命中**，结构未变。

**改动**

1. **payload**：`python/Lib/site-packages/kibo_payload/`（三个 py + 28 张模板 +
   `anchors.json` + `defaults.json` + `kibo_autopatch.py`）。更新只动 `working/`，这份能长期存活。
2. **启动钩子**：`site-packages/sitecustomize.py` → `kibo_autopatch.install(working)`。
   三样都齐就毫秒级返回；缺文件/锚点/配置才动手，日志写 `working/logs/kibo_autopatch.log`。
   逐条 try/except，失败也不影响 ok-ap 启动。
3. **`tools/install_kibo.py` 重写**：一条命令铺 payload + 装钩子 + 立刻补一遍 working；
   新增 `--repair`（只补 working）、`--no-hook`（不装钩子）。
4. **锚点备份按版本分开**：`auto_minigame_task.py.okap-orig-<版本>`，回退不会拿旧版本文件盖回去。

**验证**：v0.10.2 真解释器导入成功、`games` 含「奇波好伙伴」；已安装副本跑样本 52 张 / 26 对 / 0 未知；
**模拟官方更新**（还原官方调度文件 + 删 5 个配置键）后，下次解释器启动即自动补回，
日志 `00:04:08 [CONFIG] 补 5 个键 === 自动补装完成：5 处改动 ===`；安装器重跑 0 改动。

**未验证**：v0.10.2 实机进局判定、重置按钮位置、棋盘尺寸。

---

## 2026-12-10 · 重装 okap 后迁到 v0.10.1 + 回收旧运行目录里未入库的改动

**现象**：okap 重装，旧安装 `AzurPromilia/ok-ap/data/apps/ok-ap` 被卸载（`main.py`、
`python/python.exe` 都没了），新安装落在 `AzurPromilia/okap-god/ok-ap`，版本 **v0.10.1**，
干净一份、没有任何私有文件。

**改动**

1. **回收未入库改动**（提交 `35482f6`）：旧运行目录 `working/src` 那份比仓库 HEAD 新 85 行——
   识别入口统一缩到 1920 参考宽度（4K 下原生只认 9/18，缩后 18/18）、补 `type_25`/`type_26`
   两类模板、无解时等游戏自己重排（6 轮 × 0.4s）、认不全停手时把「最全的那帧」原图+标注存档。
2. **新增 `tools/install_kibo.py`**：幂等安装器，只做奇波（三个 py + 28 张模板 + 五条锚点
   + 配置键），**不走 autopatch 整包还原**——`_RESTORE_FILES` 里的 `combat/*`、`char/*`
   回放到 v0.10.1 会因 `Combat.__init__` 缺 `flash_settings` 直接 TypeError。
3. **装进 v0.10.1**：`working/` 补齐三个文件与模板，`auto_minigame_task.py` 打了五处锚点
   （import、类与 `games`、`_init_kibo_pair()`、运行分支、描述），配置补 31 键且不覆盖已存值。
4. **文档**：新增 `docs/kibo_install.md`（背景、内容、为什么不全量还原、操作、验证、回退、注意事项）。

**验证**：`py_compile` 全过；真解释器导入 `AutoMinigameTask` 成功且 `games` 含「奇波好伙伴」；
用**已安装副本**跑真实样本：满盘 52 张 / 8 类 / 未知 0 / 26 对 / 110ms，残局 8 张 4 对、末 2 张 1 对；
仓库 70 例单测全过；脚本重跑 0 改动（幂等）。

**未验证**：v0.10.1 实机进局判定、重置按钮位置、棋盘是否仍为 10×8。

---

## 2026-12-08 (f) · 放慢点击节奏 + 认清「重置=新开一局」+ 重置前存档截图

**现象**（用户实测 + 04:15 那局日志）：点得太快、像机器；4:15:39 出现
`无解，点重置重开`，点完 1.5 秒后 `看不到盘面，结束`——重置不是刷新，
是把整张牌面换成新的一局，任务没等新局起来就自己收工了。

**改动**

1. **两段随机延时**：同一对的两击 `250~600ms`、对与对之间再歇 `180~450ms`
   （`_两击间隔下限/上限(毫秒)`、`_对间停顿下限/上限(毫秒)`）。
   旧键 `_点击间隔下限/上限(毫秒)` 已废弃并从配置里删除。满盘 26 对
   由 8.7s 变成 21.8s，约 0.83 秒一对。
2. **重置前存档**：`_kibo_shot()` 把当前画面存到 `working/logs/kibo_shots/`，
   有盘面时另存一张标注件（每格画框，认出来的写类别号，认不出的标红写 `?`）。
   不用框架的 `screenshots/`——那边过 7 天或超 300MB 会被自动清掉。
   点完 0.8s 再存一张 `reset_after`，能看出这个按钮到底打开了什么界面。
3. **重置后等新局**：`_kibo_reset()` 轮询到「盘面出现且认得全」才返回
   （`_重开等待(秒)`=10），读不到就返回 None、上层停手并提示截图位置，
   绝不拿旧盘面接着点。
4. **不再一「无解」就重置**：`_kibo_dead_verdict()` 分三种——
   `no_pair`（一对同图案都没有，识别已失效）、`suspect`（有牌没认出来，
   或某类图案剩奇数张：牌是成对的，剩奇数只可能是认错了）、
   `dead_end`（数目都对得上，真走不通）。只有 `dead_end` 才重置。
   04:15 那局正是 `suspect`（10 张里 1 张 `?`、9 张必然有一类奇数），
   按新逻辑会停手存档而不是把一张能解的盘面拆掉。
5. `_最大重置次数` 20 → 5：每次都是真的新开一局，不该无限重开。

**验证**：单测 60 例全过（新增 `tests/test_kibo_reset.py` 14 例，锁死
「奇数张/漏认不重置」「重置前后各存一张」「两段延时范围」「最后一对不再多等」）；
满盘模拟 52 点击 / 7 帧 / 21.8s，残局 8 点击 / 2 帧 / 3.1s；
`tools/` 里用真实残局样本跑过一次存档，标注件上每格的 `列,行:类别` 可读。
已 cp 到 `working/src`，并把 `_最大重置次数=5`、`_未知重读次数=3`、
四个新延时键写进 `working/configs/AutoMinigameTask.json`。

**未实测**：21.8s 是否会被游戏倒计时（截图上是正计时 01:30 起）卡到；
「重置」按钮点下去到底打开的是新局还是别的界面——已有 `reset_after` 截图可查。

---

## 2026-12-08 (e) · 修「中途停一段时间」+ 一局 68 秒的慢

**现象**（用户实测 + 04:01 那局日志）：消得不错，但中间有一段时间完全不点；
每 5 对要 13 秒，整局 68 秒。

**根因（两条独立的问题）**

1. **停顿**：04:01:43 与 03:48:47 两处，一帧读出来 40/49 张里只有 3~5 张有标签，
   其余全判 `?`。程序认定为「识别失效」，`break` 停手；触发层看到小游戏还在，
   立刻重入，再失败……日志里连着 6 次「疑似识别失效」，约 4 秒没点击。
   实际是**刚消完牌、整盘还在放消除动画/闪光**，底色被冲淡，不是识别坏了。
2. **慢**：03:48 那局只有 1 对、投消息点完没消 → 判「后台点击没被游戏接受」，
   把 `_后台点击=False` 写进了 `self.config`。框架会保存 config，
   **这个 false 落进了 `configs/AutoMinigameTask.json`，之后每局都走框架 `click_at`**
   （移动 0.5s + 点击 + 还原 0.5s，单次 1.1s，每对 2.6s），且不再打降级日志。

**改法**
- `_kibo_read()` 最多截 `1+_未知重读次数`（默认 4）帧，间隔 `_未知重读间隔(秒)`，
  取未知最少的；某一帧连底板都没找到只当这帧作废，不判「已退出玩法」。
- 主循环加质量门：未知占比 > `_未知容忍比例`（0.35）就**不拿这帧排计划**，
  睡 0.25s 重读；连续 5 次仍认不全才停手（真识别失效也该停）。
- **点击换原生鼠标**：`_kibo_fast_click()` = `SetCursorPos` + `mouse_event`，约 30ms，
  替掉框架 `click_at` 的两次 0.5 秒等待。默认路径是这个，不再依赖 PostMessage
  （实测这游戏不认 `WM_LBUTTONDOWN`，`_后台点击` 默认改 False）。
- 点击前 `_kibo_focus()` 确认游戏在前台：真实鼠标点的是屏幕坐标，
  后台点会落到别的窗口上；切不到前台就退回框架路径。
- **降级与自适应不再写 config**：`_kibo_bg_click` / `_kibo_settle` 改成实例变量，
  每局重置。判定后台点击不通要连续 `_降级确认批次`（2）批全没消，
  单批失败可能只是动画拖住——就是这次误判的来源。
- `_kibo_dump()` 把未知格聚合成「其中 N 张不认识」，不再印一长串 `?`。

**验证**
- `unittest` 46 例全过（fast-click 5 例：默认走原生、显式开后台才投消息、
  三条降级路径、异常不写死配置；park/重读 17 例）。
- 满盘模拟仍 52 点击 / 7 帧 / 8.7s；残局 8 点击 / 2 帧 / 1.4s。
- 真机推算：每对 ≈ 0.42s（两次 25ms 移动 + 8ms 按下 + 120~260ms 间隔 + 120ms 确认），
  26 对 ≈ 11s，加 5 次复核 ≈ 13s（原 68s）。

**可调**：`_鼠标移动等待(毫秒)`=25 若点击丢，加到 40；`_未知容忍比例` 0.35 若误停就调高。

---

## 2026-12-08 (d) · 截图前把光标挪出棋盘 + 未知格重截

**现象**：最后仍有那张牌一直不点。用户判断是自己鼠标正停在屏幕中间那张牌上，
悬停高亮把底色和图案一起改了，识别在那张牌上失手。

**根因**：悬停高亮是**跟着真实光标走**的，跟后台点击无关。前一版只在开跑时挪一次，
之后降级成真实鼠标点击时，光标每次都会落在刚点的那张牌上，复核那一帧正好带高亮。

**改法**
- `_kibo_read()` 每次截图前都调 `_kibo_park_cursor()`：光标压在棋盘内才动，
  已在外面则零开销；挪完等 `_移开鼠标等待(毫秒)`（默认 150）让高亮淡出再截。
- 落点不再拍死比例，改由底板外框算：`_kibo_board_rect()` 取 `board.panel`
  向外放 1.5%（卡牌有投影），`_kibo_offboard_xy()` 优先取左右空白带，
  两边都挤才退回左上角。棋盘左右是纯背景，不会误踩「重置」或关闭按钮。
- `_kibo_restore_cursor()`：收尾把光标还回原处；用户中途自己动过（偏移 >8px）就不打扰。
- 新增 `_未知重读次数`（默认 1）：一帧里有认不出的格子就再截一帧，留认得全的那张。
  全认对时不多截，帧数不变。

**验证**
- `test_kibo_park_cursor.py` 15 例：底板缩放、有/无 panel 回退、左带/右带/角落三种落点、
  三种真实盘面的落点必须落在框外、park 必须在 capture 之前、未知重读的四种走向。
- `tools/check_kibo_park.py` 用三张真实样本跑：落点 (0.222, 0.506)，横向离棋盘 38px，
  标注图肉眼确认在左侧空白背景上（`samples/*_park_check.png`）。
- 满盘仍 52 点击 / 7 帧 / 8.7s，残局 8 点击 / 2 帧 / 1.4s，帧数没被重读拖慢。

**注意**：`_移开鼠标=False` 可整关；若实测高亮淡出更慢，只调 `_移开鼠标等待(毫秒)`。

---

## 2026-12-08 (c) · 奇波好伙伴提速：先排完整局再一口气点完

**现象**：一局 52 张要 80 秒左右，日志里从 03:03:13 跑到 03:04:34 才消到 8 张，
正计时玩法很容易超时；用户还观察到「鼠标每次点完都弹回原处」。

**根因**：慢不在识别，在两个地方
1. 点击走 `click_at` → `run_at_window_pos`：移动光标 → **睡 0.5s** → 点 →
   **再睡 0.5s** → 还原光标。单次点击就 1 秒起，26 对光这一项 50 秒。
   `GameInteraction.click` 里的 `_restore_cursor` 还会 `sleep(0.1)` 再把光标挪回去。
2. 每对都重截一帧重算，solver 只给「下一对」。

**改法**
- **一次排完整局**：`plan_all()` 边算边模拟移除，返回 `[(a,b,折数), …]` 整条序列；
  `replay_check()` 用来验证每一步在当时的盘面上都真能连（单测锁住）。
- **一口气点完**：`_kibo_run_plan()` 按计划连续点，每 `_校验间隔(对)`（默认 5）对
  才截一帧复核：这批里有一张还在就停手、拉黑、重排。整局截图从 26 帧降到 7 帧。
- **后台点击**：`_kibo_click_xy()` 直接 `PostMessage` 投 `WM_LBUTTONDOWN/UP`，
  不移动、也不还原系统光标。通道不通（一批全没消且从未成功）会自动降级回真实鼠标。
- **自适应**：只错一部分 → 判定「点太快」把 `_消除确认时长` 调到 ×1.5（上限 0.5s）。
- 调试框只在开跑前画一次格子，之后每次只画当前这一对，省掉每对 52 个 box 的绘制。
- `_单次运行时长上限(秒)` 与宝箱开锁**同名冲突**（那边是 25s，且我们的 `_init` 在其后，
  会把默认值覆盖成 300s），改名 `_奇波时长上限(秒)`。已落盘的
  `configs/AutoMinigameTask.json` 里旧的 200/1000/0.45 也一并改成 120/260/0.12。

**验证**
- `unittest`：26 例全过（新增 `test_kibo_pair_plan.py` 5 例、
  `test_kibo_fast_click.py` 4 例：消息格式 / 光标不动 / 三条降级路径）。
- 满盘模拟：**52 点击、7 帧截图、8.7s 虚拟用时**（改前 31.6s 虚拟、真机 ~80s）。
- 残局模拟：8 点击、2 帧、1.4s，一次排完 4 对。
- 假游戏吞掉前 4 / 前 10 次点击：都能靠复核发现、重排、最终清空
  （10.5s / 11.6s，多花的是重排成本）。

**可调**：`_校验间隔(对)=0` 是「只在跑完复核一次」的极限模式；
`_点击间隔下限/上限(毫秒)`、`_消除确认时长(秒)` 可按实测再压。

---

## 2026-12-08 (b) · 修「奇波好伙伴」残局卡死：网格改钉底板

**现象**（用户实测日志 + 两张截图）：52 → 8 张一路正常，但盘面正中那张牌
从头到尾没被点过；剩 8 张时程序直接判定「已停止」，不再动作。

**根因（三个叠在一起）**
1. **格点是从「当前这张牌」反推的**：`_snap()` 拿最左/最上的牌心当原点。
   盘外那条白色计时条（48×62）也被当成一张牌，原点被顶到半格上，
   所有真牌都落不到格点上 → `read()` 直接返回 `None`。
2. **`read()`/`is_active()` 写死 `min_cards=10`**：残局 ≤9 张就永远读不出牌阵，
   触发层也把「只剩 8 张」当成「小游戏已结束」直接退出。日志里 51/49/…/9
   一直是奇数，正是「少认了一张」的痕迹。
3. **图标裁剪中心取格心**：格心与卡片实际渲染位置差 1~3px，
   模板分数从 0.8 掉到 0.476 → 判成 `?`（不认识）→ 这张牌永不参与配对。
   实测残局 8 张里有 1 张这样被判掉，正好是用户看到的那张。

**改法**
- 网格改成**钉在木色底板上**：找底板（暖色、面积 >15%、宽高比 0.9~1.8）→
  按实测比例推首格与步距（`PANEL_X0/Y0/DX/DY`，两张不同盘面实测一致）。
  格点编号 (列,行) 从此绝对、跨帧稳定，残局 1 张也能读。
- 每格再用「格内白色像素包围盒」把卡片中心修回真实位置（窗口多留 5% 格距，
  避免把白边裁掉），分类中心不再偏。
- `is_active()`：有底板时只要 ≥1 张牌就算在局内；看不到底板才退回 `min_cards`。
- 兜底路径（无底板）也换成相位拟合 `_fit_axis()` + 按众数尺寸过滤，
  计时条那种异形白块不会再混进来。
- 任务层：去掉「每帧重新拟合格点」和 `_kibo_layout` 缓存；
  复核改为复用下一次读盘的帧（每对少一次截图）；每消一对都写一条 INFO 日志；
  停下时把残留盘面打进日志（`残留 8 张：(0,2)0 (5,3)8 …`），
  以后光看日志就能分辨「真无解」还是「认错了」。
- 新增 `tests/test_kibo_pair_detector.py`（5 例，用 `samples/kibo_full.jpg` /
  `samples/kibo_tail.jpg` 锁住 52 张、8 张、残局仍在局内、擦牌后编号不变）。

**验证**：`unittest` 17 例全过；满盘模拟 52 点击清空 26 对；
残局截图模拟 8 点击清空 4 对，第一对就是正中的 `(5,3)↔(7,6)`。
`samples/kibo_tail_check.png` 是新的标注图（绿框贴边、无空格误判、红框=选中的一对）。

**注意**：官方已发 v0.9.4，本次**没有**把 v0.9.4 加进 `_RESTORE_BASELINE`
（会连带把整套战斗覆盖层按 v0.9.3 基线写回去）。这次只把 3 个新文件
手工铺到 `working/src`。要不要升基线，等确认 v0.9.4 的 `src/` 变动后再说。

---

## 2026-12-08 · 新增「奇波好伙伴」自动消（自动小游戏第 4 个玩法）

**背景**：游戏里新出的连连看式小游戏（10 列 × 8 行，26 对，正计时）。
官方 `AutoMinigameTask` 本身就是「`games` 元组 + 每个玩法一个 Mixin」的结构，
所以按第四个 Mixin 接进去，主循环不动。

**新增文件（3 个，官方没有，属新增不是覆盖）**
| 文件 | 作用 |
|---|---|
| `src/image/kibo_pair_detector.py` | 白卡连通域 → 等距格点吸附 → 图案模板匹配 |
| `src/image/kibo_pair_solver.py` | 纯逻辑：≤2 折 BFS + 排序（无 cv2 依赖，可单测） |
| `src/tasks/trigger/auto_kibo_pair_task.py` | `KiboPairGameplayMixin`：读盘→选对→点→复核→无解重开 |

**接入方式**：`patches/ok_ap_autopatch.py` 加 5 条幂等锚点补丁（import / games 元组 /
`_init_kibo_pair()` / `run()` 分支 / 描述文案），任一条锚点失效只 `[SKIP]` 该条。

**踩到的坑（都写进代码注释了）**
1. **卡片包围盒宽高有 1~2px 抖动**：按「包围盒内缩」裁图标会让图标偏移，
   同一张图分数从 0.8 掉到 0.49。改成「框中心 + 0.56×格距 的正方形」裁剪，
   再在 48 模板 / 50 画布上允许 ±1px 平移 → 稳定 0.7 以上。
2. **图案模板会被拆成多张**：同一图案因噪点被切成 2~3 张模板，彼此分数 0.45~0.75，
   而不同图案之间 <0.15。载入时按 0.30 合并成一组（`_同型模板合并阈值`），
   否则同一图案拿到两个 label，永远配不上对。
3. **残局牌少**：只剩不到 10 张时算不出格距 → 记住上次格位，用
   `read_cells()` 逐格看「这块还白不白」，避免误判成「盘面已清空」。

**验证**
- `tests/test_kibo_pair_solver.py` 12 条用例（0/1/2 折、外圈、围死、未知图案不配对）
- `tools/check_kibo_board.py`：一张截图 → 盘面/张数/可连对 + 标注图
- `tools/simulate_kibo_play.py`：拿截图当假游戏跑完整局，52 点击清空 26 对、0 次重开；
  `--no-outer` 关外圈规则；另用桩验证「无解 → 点重置 → 达上限停手」分支

**官方更新后**：三个新文件在 `_RESTORE_FILES` 里，会被还原；5 条锚点补丁也会重打。
若官方改写了 `auto_minigame_task.py` 的结构，日志里能看到对应 `[SKIP]`，需人工核对。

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
