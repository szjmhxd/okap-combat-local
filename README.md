# okap-combat-local

ok-ap 本地战斗逻辑备份。用于在 ok-ap 官方自动更新（`AUTO_UPDATE`）覆盖 `working/src` 后快速还原。

## 背景

- 2026-12-02 21:19，ok-ap 自动更新到 **v0.7.0**（commit `9923ecf`），整目录覆盖 `working/src`。
- `working/` 下的本地改动全部丢失：角色实现被还原成 5 行占位类，`base_char.py` 从 566 行变回 256 行。
- 官方从 v0.6.0（`5a6310a`）到 v0.7.0 **没有修改** `src/char` 与 `src/combat`，所以覆盖纯属误伤。
- 本仓库是覆盖后从 WorkBuddy 文件历史重建的版本，已通过 `py_compile` 与 `import` 验证。

## 内容

| 文件 | 行数 | 说明 |
|---|---|---|
| `src/char/base_char.py` | 566 | 技能确认/重按、tap/hold/guard/dodge、CD 反推、元素印记 |
| `src/char/shalle.py` | 48 | 夏儿：主 C 站场，E→0.7s→3.6s 重击→R/Q→8A |
| `src/char/abby.py` | 96 | 阿比：破盾手，E→2.5s 重击→R/Q→12A→3.5s 重击，狂暴 MUST |
| `src/char/anais.py` | 47 | 艾妮丝：纯辅助，E→有光印记才 R→Q，不占场平 A |
| `src/combat/combat.py` | 629 | combo_lock、break/fury 判定、allies_acted_since、切人确认 |
| `src/combat/combat_state.py` | 101 | 槽位状态、HUD 读取 |
| `src/combat/default_scheduler.py` | 325 | 破盾窗口、黄闪格挡链、红闪闪避、站场保 E、入场协技优先 |
| `src/combat/activity.py` | 新增 | 本地新增文件，官方无 |
| `src/combat/frame_recorder.py` | 新增 | 本地新增文件，官方无 |
| `src/image/combat_hud.py` | 270 | BossState、盾徽提示、assist_ready、_debug_shield |
| `src/image/attack_flash.py` | 新增 | 本地新增文件，官方无 |
| `patches/ok_ap_autopatch.py` | 214 | 自动补丁器，位于 `python/Lib/site-packages/` |
| `patches/sitecustomize.py` | 29 | 解释器启动钩子，调用补丁器 |

官方原版 4 个角色（涂山小玉 / 末音 / 米蒂 / 米砂）未改动，不在本仓库内。

## 还原方法

1. 关闭 ok-ap。
2. 把 `src/char/`、`src/combat/`、`src/image/` 下对应文件复制回
   `C:/Game-OneDragon/ok-ap/data/apps/ok-ap/working/src/` 对应目录。
3. 若文件被官方更新删掉（`activity.py` / `frame_recorder.py` / `attack_flash.py`），同样复制回去。
4. 重新启动 ok-ap。

验证：

```bash
cd "C:/Game-OneDragon/ok-ap/data/apps/ok-ap/working"
"C:/Game-OneDragon/ok-ap/data/apps/ok-ap/python/python.exe" -m py_compile \
  src/char/base_char.py src/char/shalle.py src/char/abby.py src/char/anais.py \
  src/combat/combat.py src/combat/combat_state.py src/combat/default_scheduler.py \
  src/image/combat_hud.py
```

## 重要耦合

`default_scheduler.py` 顶部直接导入 `Anais` 和 `Shalle`，`field_holder()` / `choose_opener()` 也依赖这两个类。
**不要单独删除或还原 `shalle.py` / `anais.py`**，否则调度器会 ImportError。

## 注入器现状

`patches/sitecustomize.py` 在每次 Python 解释器启动时调用 `ok_ap_autopatch.install(working)`。
补丁器当前只维护 5 条补丁：

| 补丁 | 官方 v0.7.0 状态 | 是否仍需 |
|---|---|---|
| `any()` TypeError | 已改为 `if self.handle_login() or ...` | 不需要 |
| `start_journey` ×3 | 官方仍无「开始旅程」处理 | 需要 |
| power OCR 框 + 遍历 | 官方已上移框位，但不遍历 | 框不需要，遍历可选 |

注意：补丁器**不包含**任何角色逻辑，无法阻止本次覆盖。
