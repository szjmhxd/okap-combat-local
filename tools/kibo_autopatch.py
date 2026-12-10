"""奇波好伙伴的自动补装：ok-ap 每次更新都会重写 working/，这里在启动时补回来。

为什么需要这一层：官方更新不删我们的私有文件（`kibo_pair_detector.py` 等还在），
但会**整份覆盖 `auto_minigame_task.py` 和 `configs/AutoMinigameTask.json`**——
五条接入锚点和 31 个配置键随之消失，面板里看不到「奇波好伙伴」，功能等于没了。
2026-12-10 从 v0.10.1 升到 v0.10.2 就是这么丢的。

工作机制：
- 本文件与 `kibo_payload/` 一起放在 `python/Lib/site-packages/`，官方更新只覆盖
  `working/`，所以这份副本能长期存活；
- `sitecustomize.py` 在解释器启动时调 `install(working)`，先做一次极轻量的「齐不齐」
  预检（几个 stat + 读一个小文件），齐了立刻返回，不拖慢启动；
- 全部步骤幂等、逐条 try/except：补装失败也绝不影响 ok-ap 启动，只写一条日志。

设计上刻意不碰战斗覆盖层（`combat/*`、`char/*`）：v0.10.x 官方 `Combat.__init__`
带 `flash_settings`，回放老实现会直接 TypeError。奇波是纯新增 + 五条锚点，安全。
"""

import datetime
import json
import os
import shutil

PAYLOAD_DIRNAME = "kibo_payload"

# 需要落到 working 的文件（相对路径，payload 里同样结构）
PAYLOAD_FILES = [
    os.path.join("src", "image", "kibo_pair_detector.py"),
    os.path.join("src", "image", "kibo_pair_solver.py"),
    os.path.join("src", "tasks", "trigger", "auto_kibo_pair_task.py"),
]
ASSET_DIR = os.path.join("assets", "kibo_pair")

# 接入点：官方的小游戏调度文件
DISPATCH_REL = os.path.join("src", "tasks", "trigger", "auto_minigame_task.py")
DISPATCH_MARKER = "奇波好伙伴"
CONFIG_REL = os.path.join("configs", "AutoMinigameTask.json")


def payload_dir(explicit=None):
    if explicit:
        return os.path.abspath(explicit)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), PAYLOAD_DIRNAME)


def log(working, message):
    """改动和异常都写一行；日志本身失败就算了，不能影响启动。"""
    try:
        path = os.path.join(working, "logs", "kibo_autopatch.log")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{stamp} {message}\n")
    except Exception:
        pass


def _same_file(a, b):
    try:
        if os.path.getsize(a) != os.path.getsize(b):
            return False
        with open(a, "rb") as fa, open(b, "rb") as fb:
            return fa.read() == fb.read()
    except OSError:
        return False


def _read_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _app_version(working):
    """app.json 在 working 的上一级（data/apps/ok-ap/app.json）。"""
    try:
        data = _read_json(os.path.join(os.path.dirname(working), "app.json"), {})
        return str(data.get("current_version") or "unknown")
    except Exception:
        return "unknown"


def _files_ready(working, payload):
    """预检：三个文件在不在、内容是不是 payload 这份。"""
    for rel in PAYLOAD_FILES:
        if not _same_file(os.path.join(payload, rel), os.path.join(working, rel)):
            return False

    src_dir = os.path.join(payload, ASSET_DIR)
    dst_dir = os.path.join(working, ASSET_DIR)
    try:
        for name in os.listdir(src_dir):
            if name.lower().endswith(".png") and not os.path.isfile(os.path.join(dst_dir, name)):
                return False
    except OSError:
        return False
    return True


def _dispatch_ready(working):
    try:
        with open(os.path.join(working, DISPATCH_REL), "r", encoding="utf-8") as f:
            return DISPATCH_MARKER in f.read()
    except OSError:
        return False


def _config_ready(working):
    data = _read_json(os.path.join(working, CONFIG_REL), None)
    return isinstance(data, dict) and DISPATCH_MARKER in data


def ready(working, payload=None):
    """够不够用：文件和锚点、开关都在就算齐。

    参数键缺几个不算「不齐」——那些有默认值，能跑；只有开关缺了会 KeyError。
    """
    payload = payload_dir(payload)
    return _files_ready(working, payload) and _dispatch_ready(working) and _config_ready(working)


def copy_files(working, payload=None):
    payload = payload_dir(payload)
    copied = 0
    for rel in PAYLOAD_FILES:
        src = os.path.join(payload, rel)
        dst = os.path.join(working, rel)
        if not os.path.isfile(src):
            log(working, f"[WARN] payload 缺文件 {rel}")
            continue
        if _same_file(src, dst):
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
        copied += 1
        log(working, f"[COPY] {rel}")

    src_dir = os.path.join(payload, ASSET_DIR)
    dst_dir = os.path.join(working, ASSET_DIR)
    try:
        names = [n for n in os.listdir(src_dir) if n.lower().endswith(".png")]
    except OSError:
        names = []
    if names:
        os.makedirs(dst_dir, exist_ok=True)
    asset_copied = 0
    for name in names:
        src = os.path.join(src_dir, name)
        dst = os.path.join(dst_dir, name)
        if _same_file(src, dst):
            continue
        shutil.copy2(src, dst)
        copied += 1
        asset_copied += 1
    if asset_copied:
        log(working, f"[COPY] {ASSET_DIR} 模板 {asset_copied}/{len(names)} 张")
    return copied


def apply_anchors(working, payload=None):
    """按 payload 里的 anchors.json 打字符串补丁；锚点命中数不为 1 就跳过。"""
    payload = payload_dir(payload)
    anchors = _read_json(os.path.join(payload, "anchors.json"), [])
    if not anchors:
        log(working, "[WARN] payload 缺 anchors.json")
        return 0

    applied = 0
    version = _app_version(working)
    for item in anchors:
        try:
            path = os.path.join(working, item["rel"])
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()
            if item["marker"] in text:
                continue
            if text.count(item["old"]) != 1:
                log(working, f"[SKIP] {item['name']}：锚点命中 {text.count(item['old'])} 处")
                continue
            # 每个官方版本各留一份原文件，回退时才不会拿旧版本的文件盖回去
            orig = f"{path}.okap-orig-{version}"
            if not os.path.isfile(orig):
                shutil.copy2(path, orig)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text.replace(item["old"], item["new"], 1))
            applied += 1
            log(working, f"[PATCH] {item['name']}")
        except Exception as e:
            log(working, f"[ERROR] {item.get('name')}: {type(e).__name__}: {e}")
    return applied


def ensure_config(working, payload=None):
    """补玩法开关和参数键；已有的值一律不动（用户改过的设置要保住）。"""
    payload = payload_dir(payload)
    path = os.path.join(working, CONFIG_REL)
    data = _read_json(path, None)
    if not isinstance(data, dict):
        log(working, "[SKIP] 配置不存在或读不出来")
        return 0

    defaults = _read_json(os.path.join(payload, "defaults.json"), {})
    added = {}
    if DISPATCH_MARKER not in data:
        added[DISPATCH_MARKER] = True
    for key, value in defaults.items():
        if key not in data:
            added[key] = value
    if not added:
        return 0

    data.update(added)
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
            f.write("\n")
        os.replace(tmp, path)
    except Exception as e:
        log(working, f"[ERROR] 写配置失败: {type(e).__name__}: {e}")
        return 0
    log(working, f"[CONFIG] 补 {len(added)} 个键")
    return len(added)


def install(working, payload=None, force=False):
    """入口：齐了就什么都不做；不齐就补文件、补锚点、补配置。"""
    try:
        payload = payload_dir(payload)
        if not os.path.isdir(payload):
            return 0
        if not os.path.isfile(os.path.join(working, DISPATCH_REL)):
            return 0
        if not force and ready(working, payload):
            return 0

        changed = copy_files(working, payload) + apply_anchors(working, payload) + \
            ensure_config(working, payload)
        if changed:
            log(working, f"=== 自动补装完成：{changed} 处改动 ===")
        return changed
    except Exception as e:
        try:
            log(working, f"[ERROR] install: {type(e).__name__}: {e}")
        except Exception:
            pass
        return 0
