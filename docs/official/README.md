# 官方 AGENTS.md 快照

`AGENTS.md` 是本目录下的逐字副本，来自官方仓库
[`longer-sausage/ok-ap`](https://github.com/longer-sausage/ok-ap) 的根目录（默认分支 `main`）。
它开头写着「项目级强制规则。每次会话开始必须读取并遵守。」，所以：

- **它约束我们所有改官方代码的工作**（本地覆盖层 `src/`、给官方提的 PR、`ok_tasks/` 之外的实现）。
- **本文件不要手改。** 只由 `tools/sync_official_agents.py` 从上游覆盖，
  内容指纹记在同目录 `SYNC.json`（`sha` / `size` / `fetched_at`）。

## 检查与更新

```bash
# 开工前/收工前：只比对指纹。0 = 没变，1 = 官方改过，2 = 拉取失败
python tools/sync_official_agents.py --check

# 官方改过就落盘，脚本会打印新增/删除章节和正文 diff
python tools/sync_official_agents.py
```

本机 `git` 传不到 `github.com`（clone/push 都断在传输层），但 `gh api` 稳定，所以脚本走 API。

## 官方更新后的动作（顺序别乱）

1. 落盘快照：`python tools/sync_official_agents.py`
2. 看它打印的章节变化和 diff，判断哪些约束变了
3. **同步 `.workbuddy/memory/MEMORY.md` 的「官方 AGENTS.md」一节**（sha、变化点、新增约束）
4. 对照新规则检查我们已有的实现是否违规，违规就修（例如新增的禁用写法）
5. 若是给官方提 PR 期间，同时检查 PR 分支是否要跟着改

## 九节速查

| 章节 | 硬性要求 |
|---|---|
| 运行环境 | `uv` 管依赖（`uv sync` / `uv run`）；框架锁 `ok-script==3.0.27`（wheel 含 `ok/_bin/` 原生扩展，可直查 `.venv/Lib/site-packages/ok/`）；测试用 `run_tests.ps1` 或 `uv run python -m unittest discover -s tests`，**禁用 `python -m ok.test.RunTests`**（会在 `ok.quit()` 崩，退出码非 0）；超级队列方案 `user_data/configs/super_queue_plans.json`、定时 `user_data/super_queue/timing.json`（试跑不读写，重启从头，停止不写断点），`src/super_queue/` 管理，`SuperQueueTask` 由队列/管理页显式启动且与手动 `HomeProductionTask` 互斥，终端账本 `user_data/home/terminal.json`，旧任务/方案仅手动导入为草稿 |
| 用户数据 | 本项目自持久化数据放 `./user_data/`（常量在 `src/core/user_data.py`）；框架数据走 `configs/`、`logs/`、`screenshots/`、`ok_tasks/`、`ok_import/`，图标缓存 `cache/icons/` |
| 手动截图 | 普通 Windows 游戏只支持 `WGC` / `BitBlt_RenderFull`；**任何截图与识别都不得为了取帧去激活、置前或恢复窗口**；手动取帧统一 `src/core/game_window.py` 的 `capture_manual_frame(device_manager)` |
| 内置模板 | 只用调试版「开发 → 模板 → 截图」取**整屏原始分辨率** PNG 存 `ok_templates/`；禁止录屏抽帧、桌面/剪贴板截图、局部裁片；标注后走「拆分导出」生成 `assets/templates/<名>_<原图宽>x<高>_<左>_<上>.png`；禁止手裁或改名；同步 `src/config.py` 的 `template_matching.template_folder` 与 `FeatureList` 枚举 |
| 代码风格 | 模块 `snake_case.py`、测试 `test_*.py`、类 `PascalCase`；任务基类用 `src/core/base_game_task.py`（**不要直接继承 `BaseTask`**）；**UI 文案走 `self.tr()` + `i18n/*.po`，OCR 文本走 `assets/lang/*.json` + `self.lang`，两者不许混用**；新任务必须在 `src/config.py` 的 `onetime_tasks` / `trigger_tasks` 注册；改前先查 `docs/dev/development.md` 的目录职责表，不许顺手重构 |
| 配置键名修改 | **先在同一次提交里加 `config_key_migrations = {旧键: 新键}`，再改 `default_config`**；改完先用 `migrate_config_file_keys()` 跑迁移测试，别直接启动；同步全部 `ok.po` 的 msgid → 编译 mo → `task_i18n_helper.py check` → `scripts/validate_all.py`；同步 `docs/` 里的旧键名；用户值丢了可从日志的 `Config:init self.config = {...}` 恢复 |
| lang JSON key | 新增用语义化 key（别用旧的 `k_<md5前8位>`）；每个 key 下 6 个语言节点 `zh_CN`/`zh_TW`/`en_US`/`ja_JP`/`ko_KR`/`es_ES`，格式 `{"string": ...}` 或 `{"pattern": ...}`；lang JSON 只放 OCR 匹配文本；emoji、`└─`、HTML 标签留在代码里拼 |
| 手动截图（补充） | 本机和子会话默认 Python WGC，保留帧的 `SystemRelativeTime`；3.0.27 原生 WGC 不提供该时间戳，升级时同时复核整帧、区域读取、GPU 识别和会话重建 |
| `self.loop` | **假定每一种游戏输入都可能被吞**（鼠标/键盘/组合键/按下释放/长按/文本/移动/拖拽/滚轮）：用 `self.loop` 按「新截图→识别→操作」推进，同帧确认来源页面与条件并重新定位，输入后立即回帧、来源仍成立且未达目标就节流重试；**严禁**发一次就退出、固定睡眠假定成功、被动等待、`wait_*` 轮询或恢复 Action 生命周期；返回值/点击次数/缓存框/经过时间都不证明成功；跳过空帧/加载/未知帧，弹窗/切页后丢弃旧坐标，稳定判定用连续新帧+`active_time()`，须设总超时并保留暂停/取消/异常；切换/增减/填写/滚动/移动核对当前值或位移只补缺失，组合输入按完整手势、长按/拖拽异常时释放，限时输入过期不补发；购买/交付/开工等不可重复结算操作仅在对象/数量/成本/提交前状态一致时节流重试、见生效即停并核验，无法区分已提交与失败则留待核对记录安全退出，禁重复记账/跨批次重放；测试须覆盖连续吞输入、输入延迟、目标已达、来源消失、未知帧、超时与松键清理，详见 `docs/dev/screen_loops.md`；禁裸写 `while self.active_time() - start < t:` / `while time.monotonic() < deadline:` + `next_frame()` |

上表最后一节对应原文 `## 循环与重试规范（`self.loop`）`。全文共 8 个 `##` 章节，
上表按「最容易被违反」的顺序重排过，**判断以快照原文为准**。
