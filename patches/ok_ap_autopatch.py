"""ok-ap 本地修复自动补丁器（v2）。

由 sitecustomize 在每次 Python 解释器启动时调用，做两件事：

  A. 整文件还原（restore）
     ok-ap 的自动更新会整目录覆盖 working/src，把本地战斗增强（角色连招、
     破盾/格挡/闪避调度、HUD 增强）全部换回官方版。这里从 site-packages 内
     自带的 payload 目录把本地版本写回去。payload 不在 working 下，更新不会碰。

  B. 字符串补丁（patches，v1 遗留）
     早期为绕开官方 bug 写的 old->new 文本替换。官方 v0.7.0 已修复大部分，
     锚点找不到时自动跳过，保留只是为了兼容尚未升级的版本。

安全约束（任何一条不满足就跳过，绝不写坏 working）：
  - 只在 app.json 的 current_version 命中 _RESTORE_BASELINE 时还原；
    版本不符说明接口可能变了，硬塞旧代码会 ImportError / 逻辑错乱。
  - 每个文件内容与 payload 完全一致时不写盘（幂等，避免每次启动都改 mtime
    导致 Python 反复重编译）。
  - 覆盖前把「被替换掉的原始内容」快照到 logs/okap-restore-upstream/<时间戳>/，
    方便回溯官方改了什么。
  - 所有异常都被捕获并写日志，绝不影响 ok-ap 启动。
"""
import os
import json
import shutil
import datetime

_LOG_NAME = "ok-ap-autopatch.log"

# 生效基线：只有这些 app 版本才执行整文件还原。
# 官方发新版本后，先确认本地 payload 仍能 import / 跑通，再把新版本号加进来。
# v0.8.0 核对记录（2026-12-03）：
#   - src/char/* 官方未动；
#   - src/combat/combat.py 仅新增 acquire_target()（刷闪用），已同步进 payload；
#   - commission_daily_task.py 官方重写体力读取与结算页，比本地补丁更完整，不再还原该文件。
# v0.8.1 核对记录（2026-12-04）：
#   - src/char/* 官方未动，base_char.py / combat.py 均无变更；
#   - src/image/combat_hud.py 官方修了小玉挥扇粉色弧光误判血条（新增
#     _has_health_gradient + 短横核），已把该修复手工移植进 payload 的同名文件，
#     其余本地扩展（破盾提示识别等）保持不变；
#   - route/* 与 commission/kibo_hunt 官方改动不影响本地覆盖文件。
# v0.9.0 核对记录（2026-12-05）：创意工坊 + 战斗方案（registry/meta）落地，官方未改
#   base_char.py / combat_hud.py；combat.py 只改了方案加载机制（Combat(task, META)
#   → Combat(task)），已改成 meta 可选参数兼容两种调用。
#
# v0.9.2 核对记录（2026-12-06）：
#   - src/combat/combat.py：官方新增「三名角色均为默认则中断」校验（validate_team 首段），
#     已手工移植进 payload 的同名方法；
#   - src/image/combat_hud.py：官方新增 on_foot_attack_visible（navigation.py 用）与
#     _boss_bar / boss_health_width（shiny_scheduler.py 用）。这两个符号被我们**不覆盖**
#     的官方模块 import，缺一个就 ImportError，已补进 payload；
#   - src/char/* 官方零改动；claim_daily_task / run_route_task / route/* 的改动不在覆盖范围。
#
# v0.9.3 核对记录（2026-12-07）：修「大世界 boss 误判提前脱战」，改的是我们**覆盖**的两个文件：
#   - src/image/combat_hud.py：新增 BOSS_BAR_WIDTH=610（被官方 route/shiny_scheduler.py
#     import，必须导出）、_bar_edge_coverage 同行扫描（逐列挑亮暗像素会被草地把成假横线）、
#     battle_visible 把 _boss_bar 纳入判据（残血红条只剩几像素/被闪光盖住）。均已移植；
#   - src/combat/combat.py：HUD_HIDE_TIMEOUT=6.0 / COMBAT_EXIT_DELAY=0.8 / _record_battle_hud /
#     detect_in_combat 用 team_state 槽位数量 + _exit_check_since / switch_to 按可见时间扣超时。
#     已移植，并保留本地独有的 search_enemy（转视角找怪，官方没有这段）。
#   - src/core/base_mixin/map_mixin.py 官方 +55 行（pan 重试 + opencc 繁简），不在覆盖范围；
#     已实测应用解释器内 opencc / src.image.stability / map_mixin 均可导入，雷达功能不受影响。
_RESTORE_BASELINE = {"v0.7.0", "v0.8.0", "v0.8.1", "v0.9.0", "v0.9.1", "v0.9.2", "v0.9.3"}

# 需要还原的文件（相对 working/）。活动/录制/闪白三个本地新增模块被
# combat.py 与 default_scheduler.py 硬引用，缺一个就 ImportError，必须一起还原。
_RESTORE_FILES = [
    # 角色打法模板（按战斗定位标签分档）
    os.path.join("src", "char", "_roles.py"),
    os.path.join("src", "char", "base_char.py"),
    # 按战斗定位总表重写的 20 个角色（官方 4 个不动）
    os.path.join("src", "char", "abby.py"),
    os.path.join("src", "char", "anais.py"),
    os.path.join("src", "char", "cathbelle.py"),
    os.path.join("src", "char", "faridah.py"),
    os.path.join("src", "char", "han_youyou.py"),
    os.path.join("src", "char", "katalua.py"),
    os.path.join("src", "char", "lan_xiangzi.py"),
    os.path.join("src", "char", "lily.py"),
    os.path.join("src", "char", "luoqing.py"),
    os.path.join("src", "char", "luruka.py"),
    os.path.join("src", "char", "maple.py"),
    os.path.join("src", "char", "minamoto_chiyo.py"),
    os.path.join("src", "char", "nono.py"),
    os.path.join("src", "char", "peipei.py"),
    os.path.join("src", "char", "pengpeng.py"),
    os.path.join("src", "char", "ruby.py"),
    os.path.join("src", "char", "shalle.py"),
    os.path.join("src", "char", "starborn.py"),
    os.path.join("src", "char", "symphoria.py"),
    os.path.join("src", "char", "terara.py"),
    os.path.join("src", "combat", "combat.py"),
    os.path.join("src", "combat", "combat_state.py"),
    os.path.join("src", "combat", "default_scheduler.py"),
    os.path.join("src", "combat", "activity.py"),
    os.path.join("src", "combat", "frame_recorder.py"),
    os.path.join("src", "image", "combat_hud.py"),
    os.path.join("src", "image", "attack_flash.py"),
    # 私有工具：雷达采样（逐锚点传送 + 按 V 截图）。官方无此文件，属新增而非覆盖。
    os.path.join("src", "tasks", "onetime", "radar_sample_task.py"),
    # 私有工具：雷达狩猎（逐点扫描 + 命中即暂停通知）。
    os.path.join("src", "tasks", "onetime", "radar_hunt_task.py"),
    # 私有玩法：奇波好伙伴（连连看）检测 / 求解 / 自动消除。
    # 官方无此三个文件，属新增而非覆盖；AutoMinigameTask 的接入靠字符串补丁。
    os.path.join("src", "image", "kibo_pair_detector.py"),
    os.path.join("src", "image", "kibo_pair_solver.py"),
    os.path.join("src", "tasks", "trigger", "auto_kibo_pair_task.py"),
]


def _log(working, msg):
    try:
        log_dir = os.path.join(working, "logs")
        os.makedirs(log_dir, exist_ok=True)
        path = os.path.join(log_dir, _LOG_NAME)
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{ts} {msg}\n")
    except Exception:
        pass


def _backup_once(path):
    backup = path + ".okap-orig"
    if not os.path.exists(backup):
        try:
            with open(path, "r", encoding="utf-8") as src:
                data = src.read()
            with open(backup, "w", encoding="utf-8") as dst:
                dst.write(data)
        except Exception:
            pass


def _norm(text):
    """统一换行与 BOM，避免 CRLF/LF 差异被误判成「内容不同」而反复写盘。"""
    if text.startswith("\ufeff"):
        text = text[1:]
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _read_text(path):
    with open(path, "r", encoding="utf-8", errors="strict") as f:
        return f.read()


def _payload_root():
    """payload 与本文件同级：site-packages/ok_ap_restore_payload。

    更新只覆盖 working/，所以这份副本能长期存活。
    """
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "ok_ap_restore_payload")


def _app_version(working):
    """从 working 的上一级目录读 app.json 的 current_version。"""
    app_json = os.path.join(os.path.dirname(os.path.abspath(working)), "app.json")
    try:
        with open(app_json, "r", encoding="utf-8") as f:
            return (json.load(f) or {}).get("current_version")
    except Exception:
        return None


def _snapshot_dir(working):
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    return os.path.join(working, "logs", "okap-restore-upstream", ts)


def _save_upstream(working, rel, text, snapshot):
    """把将被覆盖的官方内容存一份到快照目录（保留目录结构）。"""
    try:
        dst = os.path.join(snapshot, rel) if snapshot else None
        if not dst:
            return
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    except Exception as e:
        _log(working, f"[WARN] snapshot {rel}: {type(e).__name__}: {e}")


def restore(working):
    """把 _RESTORE_FILES 从 payload 写回 working。返回实际写盘的文件数。"""
    payload = _payload_root()
    if not os.path.isdir(payload):
        _log(working, f"[SKIP-RESTORE] payload missing: {payload}")
        return 0

    version = _app_version(working)
    forced = os.environ.get("OKAP_FORCE_RESTORE") == "1"
    if version not in _RESTORE_BASELINE and not forced:
        _log(
            working,
            f"[SKIP-RESTORE] app version={version!r} not in baseline "
            f"{sorted(_RESTORE_BASELINE)}; 确认兼容后把版本号加入 _RESTORE_BASELINE "
            f"或设 OKAP_FORCE_RESTORE=1",
        )
        return 0

    snapshot = None  # 懒创建：只在真的需要覆盖时才落快照
    changed = 0
    same = 0
    missing = 0

    for rel in _RESTORE_FILES:
        src = os.path.join(payload, rel)
        dst = os.path.join(working, rel)
        try:
            if not os.path.isfile(src):
                missing += 1
                _log(working, f"[ERROR-RESTORE] payload lacks {rel}")
                continue

            want = _norm(_read_text(src))
            have = None
            if os.path.isfile(dst):
                try:
                    have = _norm(_read_text(dst))
                except UnicodeDecodeError:
                    have = None  # 编码异常视为需要还原

            if have == want:
                same += 1
                continue

            if snapshot is None:
                snapshot = _snapshot_dir(working)
            if have is not None:
                _save_upstream(working, rel, have, snapshot)

            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "w", encoding="utf-8", newline="\n") as f:
                f.write(want)
            changed += 1
            state = "create" if have is None else "overwrite"
            _log(working, f"[RESTORE] {rel} ({state}, {len(want.splitlines())} lines)")
        except Exception as e:
            _log(working, f"[ERROR-RESTORE] {rel}: {type(e).__name__}: {e}")

    if changed:
        _log(
            working,
            f"=== restore done: {changed} file(s) rewritten, {same} already local, "
            f"{missing} missing in payload (app {version}) ===",
        )
    return changed


# ---- 字符串补丁（v1 遗留） ---------------------------------------------------
# 每项: (名称, 相对路径, 已打补丁标记, 官方原始锚点, 修复后文本)
# 官方 v0.7.0 已修复其中大部分，锚点 count=0 时自动跳过。

_P_ANY_OLD = '''        except PageNotFoundError:
            if any(
                self.handle_login(),
                self.handle_confirm(),
                self.handle_claim_popup(),
            ):
                self.sleep(self.once_sleep_time)'''

_P_ANY_NEW = '''        except PageNotFoundError:
            handled = any(
                handler()
                for handler in (
                    self.handle_start_journey,
                    self.handle_login,
                    self.handle_confirm,
                    self.handle_claim_popup,
                )
            )
            if handled:
                self.sleep(self.once_sleep_time)'''

_P_CONST_OLD = '''def _round_ratio(value):'''

_P_CONST_NEW = '''# 游戏启动后的「开始旅程」按钮：底部中央的亮色文字带。
# 用无 OCR 的文字带检测（只认亮色文字 + 结构判据），不依赖具体语言文本，
# 因此中文「开始旅程」/ 英文 "Start Journey" / 日文等都能命中。
START_JOURNEY_BOX = (0.43, 0.80, 0.57, 0.86)
START_JOURNEY_BUTTON = ButtonThresholds.for_button(
    text_hsv=((0, 0, 170), (180, 100, 255)),
    name="start_journey",
)

def _round_ratio(value):'''

_P_METHOD_OLD = '''    def handle_login(self):'''

_P_METHOD_NEW = '''    def handle_start_journey(self):
        """检测游戏启动后的「开始旅程」按钮并点击进入游戏。

        用无 OCR 的亮色文字带检测，不依赖具体语言文本，兼容多语言。
        仅在页面无法识别（PageNotFoundError）时由 ``_ensure_main`` 调用。
        """
        result = self.find_button(
            self.box_of_screen(*START_JOURNEY_BOX),
            thresholds=START_JOURNEY_BUTTON,
        )
        if not result:
            return False
        self.log_info("检测到开始旅程按钮，点击进入游戏")
        self.click(result)
        return True

    def handle_login(self):'''

_P_LOOP_OLD = '''        for _ in self.loop(time_out, yield_frame=False, raise_if_time_out=False):
            if self._ensure_main(esc):'''

_P_LOOP_NEW = '''        for _ in self.loop(time_out, yield_frame=False, raise_if_time_out=False):
            # 启动后的「开始旅程」页可能被页面拓扑识别为某个已知页面，导致
            # ui_ensure 走导航循环而不抛 PageNotFoundError。因此在每轮开头
            # 先检测一次，命中即点击进入游戏，避免卡在该页空转。
            if self.handle_start_journey():
                self.sleep(max(self.once_sleep_time, 2))
                continue
            if self._ensure_main(esc):'''

# 官方 v0.9.3 把 `if any(self.handle_login(), ...)` 改成 or 链，并把
# ensure_main 的循环体改成 deadline 预算式，上面两个锚点因此失效（count=0）。
# 以下两条是等价的 v0.9.3+ 版本：锚点只在新结构里存在，旧版本自动跳过。
_P_CHAIN93_OLD = '''        except PageNotFoundError:
            if self.handle_login() or self.handle_confirm() or self.handle_claim_popup():
                self.sleep(self.once_sleep_time)'''

_P_CHAIN93_NEW = '''        except PageNotFoundError:
            if (self.handle_start_journey() or self.handle_login()
                    or self.handle_confirm() or self.handle_claim_popup()):
                self.sleep(self.once_sleep_time)'''

_P_LOOP93_OLD = '''        for _ in self.loop(time_out, yield_frame=False, raise_if_time_out=False):
            remaining = deadline - self.active_time()'''

_P_LOOP93_NEW = '''        for _ in self.loop(time_out, yield_frame=False, raise_if_time_out=False):
            # START_JOURNEY_HOOK 启动后的「开始旅程」页可能被页面拓扑识别成某个已知页面，
            # ui_ensure 于是走导航循环而不抛 PageNotFoundError；每轮开头先检测一次，
            # 命中即点击进入游戏，避免卡在该页空转。
            if self.handle_start_journey():
                self.sleep(max(self.once_sleep_time, 2))
                continue
            remaining = deadline - self.active_time()'''

_P_POWER_OLD = '''    def _get_power(self):
        for _ in self.loop(3, raise_if_time_out=CannotFindException('Failed to get power.')):
            boxes = self.ocr(box=self.box_of_screen(0.8635, 0.0417, 0.9187, 0.0593))
            if not boxes or not (result := boxes[0].name):
                continue
            if result.count('/') != 1:
                continue
            return int(result.split('/')[0])'''

_P_POWER_NEW = '''    def _get_power(self):
        for _ in self.loop(3, raise_if_time_out=CannotFindException('Failed to get power.')):
            # 原框 (0.8635,0.0417,0.9187,0.0593) 纵向偏低，只截到数字下半截
            # （3840x2160 下数字实际在 y≈43~79，原框在 y≈90~128），导致 OCR 失败。
            # 扩大到右上角整条，完整覆盖「数字/300」，宝箱遮罩时也能读到。
            boxes = self.ocr(box=self.box_of_screen(0.82, 0.0, 1.0, 0.08))
            # 扩大后的框内可能同时识别到别的数字（例如旁边的「8」），
            # 必须遍历全部结果取形如「115/300」的那一项，而不是只看 boxes[0]。
            for box in boxes or []:
                result = (box.name or '').strip()
                if result.count('/') != 1:
                    continue
                current, _, total = result.partition('/')
                if current.isdigit() and total.isdigit():
                    return int(current)'''

_P_TASK_OLD = '''        ["src.tasks.onetime.run_route_task", "RunRouteTask"],'''

_P_TASK_NEW = '''        ["src.tasks.onetime.run_route_task", "RunRouteTask"],
        ["src.tasks.onetime.radar_sample_task", "RadarSampleTask"],'''

# 猎取任务排在采样之后注册：old 依赖上面那条已经把 sample 写进去。
_P_HUNT_OLD = '''        ["src.tasks.onetime.radar_sample_task", "RadarSampleTask"],'''

_P_HUNT_NEW = '''        ["src.tasks.onetime.radar_sample_task", "RadarSampleTask"],
        ["src.tasks.onetime.radar_hunt_task", "RadarHuntTask"],'''

# ---- 小游戏：接第四个玩法「奇波好伙伴」 -------------------------------------
# 官方 AutoMinigameTask 是「games 元组 + 每个玩法一个 Mixin」的结构，
# 加玩法只有 4 处锚点。每处的 marker 都只在自己打完之后才出现，
# 所以四条补丁互不吞没（apply() 是「marker 在就跳过」）。
_P_MINIGAME_IMPORT_OLD = '''from src.tasks.trigger.treasure_unlock_task import TreasureUnlockGameplayMixin'''

_P_MINIGAME_IMPORT_NEW = '''from src.tasks.trigger.treasure_unlock_task import TreasureUnlockGameplayMixin
from src.tasks.trigger.auto_kibo_pair_task import KiboPairGameplayMixin'''

_P_MINIGAME_CLASS_OLD = '''class AutoMinigameTask(JengaGameplayMixin, RhythmGameplayMixin, TreasureUnlockGameplayMixin, BaseGameTask, TriggerTask):
    games = ("祖赞卡之梯", "音游", "宝箱开锁")'''

_P_MINIGAME_CLASS_NEW = '''class AutoMinigameTask(JengaGameplayMixin, RhythmGameplayMixin, TreasureUnlockGameplayMixin, KiboPairGameplayMixin, BaseGameTask, TriggerTask):
    games = ("祖赞卡之梯", "音游", "宝箱开锁", "奇波好伙伴")'''

_P_MINIGAME_INIT_OLD = '''        self._init_treasure()'''

_P_MINIGAME_INIT_NEW = '''        self._init_treasure()
        self._init_kibo_pair()'''

_P_MINIGAME_BRANCH_OLD = '''            elif self.config["宝箱开锁"] and self._lock_visible(frame):
                game, sample, play = "宝箱开锁", self._track_sample(frame), self._unlock_chest'''

_P_MINIGAME_BRANCH_NEW = '''            elif self.config["宝箱开锁"] and self._lock_visible(frame):
                game, sample, play = "宝箱开锁", self._track_sample(frame), self._unlock_chest
            elif self.config["奇波好伙伴"] and self._kibo().is_active(frame):
                game, sample, play = "奇波好伙伴", self._kibo_pair_sample(frame), self._play_kibo_pair'''

_P_MINIGAME_DESC_OLD = '''        self.description = self.tr("检测到已启用的小游戏时，自动完成祖赞卡之梯、音游或宝箱开锁。")'''

_P_MINIGAME_DESC_NEW = '''        self.description = self.tr("检测到已启用的小游戏时，自动完成祖赞卡之梯、音游、宝箱开锁或奇波好伙伴。")'''

_PATCHES = [
    (
        "any() TypeError",
        os.path.join("src", "core", "base_game_task.py"),
        "handled = any(\n                handler()",
        _P_ANY_OLD,
        _P_ANY_NEW,
    ),
    (
        "start_journey constants",
        os.path.join("src", "core", "base_game_task.py"),
        "START_JOURNEY_BOX = ",
        _P_CONST_OLD,
        _P_CONST_NEW,
    ),
    (
        "start_journey handler",
        os.path.join("src", "core", "base_game_task.py"),
        "def handle_start_journey(self):",
        _P_METHOD_OLD,
        _P_METHOD_NEW,
    ),
    (
        "start_journey loop hook",
        os.path.join("src", "core", "base_game_task.py"),
        "if self.handle_start_journey():",
        _P_LOOP_OLD,
        _P_LOOP_NEW,
    ),
    (
        # v0.9.3+ 结构：登录/确认/领取弹窗改成 or 链
        "start_journey chain (v0.9.3+)",
        os.path.join("src", "core", "base_game_task.py"),
        "self.handle_start_journey() or self.handle_login()",
        _P_CHAIN93_OLD,
        _P_CHAIN93_NEW,
    ),
    (
        # v0.9.3+ 结构：ensure_main 循环体改成 deadline 预算式
        "start_journey loop hook (v0.9.3+)",
        os.path.join("src", "core", "base_game_task.py"),
        "# START_JOURNEY_HOOK",
        _P_LOOP93_OLD,
        _P_LOOP93_NEW,
    ),
    (
        "power OCR box + iterate",
        os.path.join("src", "tasks", "onetime", "commission_daily_task.py"),
        "current, _, total = result.partition('/')",
        _P_POWER_OLD,
        _P_POWER_NEW,
    ),
    (
        "register radar sample task",
        os.path.join("src", "config.py"),
        "RadarSampleTask",
        _P_TASK_OLD,
        _P_TASK_NEW,
    ),
    (
        "register radar hunt task",
        os.path.join("src", "config.py"),
        "RadarHuntTask",
        _P_HUNT_OLD,
        _P_HUNT_NEW,
    ),
    (
        "minigame import kibo pair",
        os.path.join("src", "tasks", "trigger", "auto_minigame_task.py"),
        "import KiboPairGameplayMixin",
        _P_MINIGAME_IMPORT_OLD,
        _P_MINIGAME_IMPORT_NEW,
    ),
    (
        "minigame register kibo pair",
        os.path.join("src", "tasks", "trigger", "auto_minigame_task.py"),
        "KiboPairGameplayMixin, BaseGameTask",
        _P_MINIGAME_CLASS_OLD,
        _P_MINIGAME_CLASS_NEW,
    ),
    (
        "minigame init kibo pair",
        os.path.join("src", "tasks", "trigger", "auto_minigame_task.py"),
        "self._init_kibo_pair()",
        _P_MINIGAME_INIT_OLD,
        _P_MINIGAME_INIT_NEW,
    ),
    (
        "minigame branch kibo pair",
        os.path.join("src", "tasks", "trigger", "auto_minigame_task.py"),
        '"奇波好伙伴", self._kibo_pair_sample',
        _P_MINIGAME_BRANCH_OLD,
        _P_MINIGAME_BRANCH_NEW,
    ),
    (
        # 描述里补上新玩法；官方改了措辞就 count=0 跳过，不影响其它补丁
        "minigame desc kibo pair",
        os.path.join("src", "tasks", "trigger", "auto_minigame_task.py"),
        "音游、宝箱开锁或奇波好伙伴",
        _P_MINIGAME_DESC_OLD,
        _P_MINIGAME_DESC_NEW,
    ),
]


def apply(working):
    """在 working 目录应用所有字符串补丁（幂等）。返回变更数量。"""
    changed = 0
    for name, rel, marker, old, new in _PATCHES:
        path = os.path.join(working, rel)
        try:
            if not os.path.isfile(path):
                _log(working, f"[SKIP] {name}: file not found")
                continue
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()

            if marker in text:
                # 已打补丁
                continue

            count = text.count(old)
            if count != 1:
                # 官方已修复或代码结构变化
                _log(working, f"[SKIP] {name}: anchor count={count} (upstream fixed or changed)")
                continue

            _backup_once(path)
            text = text.replace(old, new, 1)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            changed += 1
            _log(working, f"[APPLY] {name} -> {rel}")
        except Exception as e:
            _log(working, f"[ERROR] {name}: {type(e).__name__}: {e}")
    return changed


def install(working):
    """入口：先整文件还原，再打字符串补丁。每次启动写一条汇总日志。"""
    try:
        restored = restore(working)
    except Exception as e:
        restored = 0
        _log(working, f"[ERROR-RESTORE] {type(e).__name__}: {e}")
    try:
        patched = apply(working)
    except Exception as e:
        patched = 0
        _log(working, f"[ERROR] apply: {type(e).__name__}: {e}")
    _log(
        working,
        f"=== startup check: restored {restored} file(s), applied {patched} patch(es), "
        f"version={_app_version(working)} ===",
    )
    return restored + patched
