"""把「奇波好伙伴」装进指定的 ok-ap 运行目录，并装上「更新后自动补回」的钩子。

装法分两层：

1. **payload**（`python/Lib/site-packages/kibo_payload/`）：三个 py、模板库、锚点表、
   参数默认值。官方更新只覆盖 `working/`，所以这份副本一直在。
2. **钩子**（`site-packages/kibo_autopatch.py` + `sitecustomize.py`）：每次 ok-ap 启动时
   做一次极轻量预检，发现 `working/` 被更新冲掉了就自动补文件、补锚点、补配置。

为什么不走 `patches/ok_ap_autopatch.py` 的整包还原：它的 `_RESTORE_FILES` 里带着
`combat/*` 和 20 个 `char/*`，v0.10.x 官方 `Combat.__init__` 带 `flash_settings`，
回放老实现会直接 TypeError。奇波是纯新增 + 五条锚点，只装它。

用法（仓库根目录）：

    python tools/install_kibo.py                  # 自动找运行目录，装文件 + 钩子
    python tools/install_kibo.py --dry-run        # 只看会改什么
    python tools/install_kibo.py --no-hook        # 只装这一次，不装自动补回
    python tools/install_kibo.py --repair         # 只让钩子立刻补一遍（不重建 payload）

做完要重启 ok-ap：Python 早把旧模块加载进内存了。
"""

import argparse
import importlib.util
import json
import os
import shutil
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(REPO, "tools")

KIBO_FILES = [
    os.path.join("src", "image", "kibo_pair_detector.py"),
    os.path.join("src", "image", "kibo_pair_solver.py"),
    os.path.join("src", "tasks", "trigger", "auto_kibo_pair_task.py"),
]
ASSET_DIR = os.path.join("assets", "kibo_pair")
DISPATCH_REL = os.path.join("src", "tasks", "trigger", "auto_minigame_task.py")

CANDIDATES = [
    os.path.join(REPO, "..", "..", "okap-god", "ok-ap", "data", "apps", "ok-ap", "working"),
    os.path.join(REPO, "..", "data", "apps", "ok-ap", "working"),
]

SITECUSTOMIZE = '''"""ok-ap 启动钩子：官方更新重写 working/ 后，自动把奇波好伙伴补回来。

放在 python/Lib/site-packages/，官方更新只覆盖 working 目录，所以本文件与
kibo_payload/ 能长期存活。任何异常都吞掉，绝不影响 ok-ap 正常启动。
"""
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_APP_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
_WORKING = os.path.join(_APP_ROOT, "working")

if os.path.isfile(os.path.join(_WORKING, "src", "tasks", "trigger", "auto_minigame_task.py")):
    try:
        import kibo_autopatch

        kibo_autopatch.install(_WORKING)
    except Exception:
        pass
'''


def _norm(path):
    return os.path.normpath(os.path.abspath(path))


def _log(tag, msg):
    print(f"[{tag}] {msg}")


def find_target():
    for cand in CANDIDATES:
        cand = _norm(cand)
        if os.path.isfile(os.path.join(cand, "main.py")):
            return cand
    return None


def check_target(working):
    trigger = os.path.join(working, DISPATCH_REL)
    if not os.path.isfile(trigger):
        raise SystemExit(f"目标不像 ok-ap 运行目录：找不到 {trigger}")
    return trigger


def app_version(working):
    """working 的上一级是 data/apps/ok-ap，app.json 在那里。"""
    try:
        with open(os.path.join(os.path.dirname(working), "app.json"), "r", encoding="utf-8") as f:
            return (json.load(f) or {}).get("current_version")
    except Exception:
        return None


def site_packages(working):
    """working 是 <安装>/data/apps/ok-ap/working，解释器在 <安装>/data/apps/ok-ap/python。"""
    app_dir = os.path.dirname(working)
    return os.path.join(app_dir, "python", "Lib", "site-packages")


def load_patch_module():
    path = os.path.join(REPO, "patches", "ok_ap_autopatch.py")
    spec = importlib.util.spec_from_file_location("_okap_patch_anchors", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def kibo_anchors():
    module = load_patch_module()
    entries = [e for e in module._PATCHES if "kibo" in e[0]]
    rows = [
        {"name": name, "rel": rel, "marker": marker, "old": old, "new": new}
        for name, rel, marker, old, new in entries
    ]
    if len(rows) != 5:
        _log("WARN", f"预期 5 条奇波锚点，实际 {len(rows)} 条")
    return rows


def kibo_defaults():
    """从任务类读默认配置，避免脚本里再抄一份键和默认值。"""
    sys.path.insert(0, REPO)
    try:
        from src.tasks.trigger.auto_kibo_pair_task import KiboPairGameplayMixin

        class _Stub(KiboPairGameplayMixin):
            def __init__(self):
                self.config = {}
                self.default_config = {}
                self._init_kibo_pair()

        return dict(_Stub().default_config)
    finally:
        sys.path.pop(0)


def build_payload(working, dry_run):
    """把要装的东西铺到 site-packages/kibo_payload/。返回 payload 目录。"""
    payload = os.path.join(site_packages(working), "kibo_payload")
    plan = []

    for rel in KIBO_FILES:
        plan.append((os.path.join(REPO, rel), os.path.join(payload, rel)))
    asset_src = os.path.join(REPO, ASSET_DIR)
    for name in sorted(os.listdir(asset_src)):
        if name.lower().endswith(".png"):
            plan.append((os.path.join(asset_src, name), os.path.join(payload, ASSET_DIR, name)))
    plan.append((os.path.join(TOOLS, "kibo_autopatch.py"), os.path.join(payload, "kibo_autopatch.py")))

    written = 0
    for src, dst in plan:
        same = os.path.isfile(dst) and open(src, "rb").read() == open(dst, "rb").read()
        if same:
            continue
        if dry_run:
            _log("PLAN", f"payload ← {os.path.relpath(dst, payload)}")
        else:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
        written += 1

    for name, data in (("anchors.json", kibo_anchors()), ("defaults.json", kibo_defaults())):
        dst = os.path.join(payload, name)
        text = json.dumps(data, ensure_ascii=False, indent=2)
        current = None
        if os.path.isfile(dst):
            with open(dst, "r", encoding="utf-8") as f:
                current = f.read()
        if current == text:
            continue
        if dry_run:
            _log("PLAN", f"payload ← {name}")
        else:
            os.makedirs(payload, exist_ok=True)
            with open(dst, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        written += 1

    _log("PAYLOAD", f"{payload}（写入 {written} 个）" + ("，dry-run 未落盘" if dry_run else ""))
    return payload


def install_hook(working, dry_run):
    """把 kibo_autopatch 和 sitecustomize 放进 site-packages。"""
    sp = site_packages(working)
    if not os.path.isdir(sp):
        _log("WARN", f"没找到 site-packages：{sp}，跳过钩子")
        return False

    src = os.path.join(TOOLS, "kibo_autopatch.py")
    dst = os.path.join(sp, "kibo_autopatch.py")
    same = os.path.isfile(dst) and open(src, "rb").read() == open(dst, "rb").read()
    if same:
        _log("DONE", "kibo_autopatch.py 已是最新")
    elif dry_run:
        _log("PLAN", f"写 {dst}")
    else:
        shutil.copy2(src, dst)
        _log("HOOK", dst)

    dst = os.path.join(sp, "sitecustomize.py")
    current = None
    if os.path.isfile(dst):
        with open(dst, "r", encoding="utf-8") as f:
            current = f.read()
    if current == SITECUSTOMIZE:
        _log("DONE", "sitecustomize.py 已是最新")
    elif dry_run:
        _log("PLAN", f"写 {dst}")
    else:
        with open(dst, "w", encoding="utf-8", newline="\n") as f:
            f.write(SITECUSTOMIZE)
        _log("HOOK", dst)

    _log("NEXT", "以后更新覆盖 working/ 时，启动会自动补回；日志见 working/logs/kibo_autopatch.log")
    return True


def run_install(working, payload, dry_run):
    """走一遍真正的补装（与启动钩子同一个实现），保证脚本和钩子行为一致。"""
    spec = importlib.util.spec_from_file_location(
        "_kibo_autopatch", os.path.join(TOOLS, "kibo_autopatch.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    if dry_run:
        _log("PLAN", f"三个文件与模板：{'已齐' if module._files_ready(working, payload) else '需补'}")
        _log("PLAN", f"调度锚点：{'已打' if module._dispatch_ready(working) else '需打 5 条'}")
        _log("PLAN", f"配置开关：{'已齐' if module._config_ready(working) else '需补'}")
        return 0

    log_path = os.path.join(working, "logs", "kibo_autopatch.log")
    before = _read_lines(log_path)
    changed = module.install(working, payload, force=True)
    for line in _read_lines(log_path)[len(before):]:
        _log("PATCH", line)
    return changed


def _read_lines(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return [ln.rstrip() for ln in f]
    except Exception:
        return []


def main():
    parser = argparse.ArgumentParser(description="把奇波好伙伴装进 ok-ap 运行目录")
    parser.add_argument("--target", help="ok-ap 的 working 目录")
    parser.add_argument("--dry-run", action="store_true", help="只打印不落盘")
    parser.add_argument("--no-hook", action="store_true", help="不装自动补回钩子")
    parser.add_argument("--repair", action="store_true", help="跳过 payload 重建，只补一遍 working")
    args = parser.parse_args()

    working = _norm(args.target) if args.target else find_target()
    if not working:
        raise SystemExit("没找到运行目录，请用 --target 指定")

    _log("TARGET", f"{working}（{app_version(working)}）")
    check_target(working)

    payload = os.path.join(site_packages(working), "kibo_payload")
    if not args.repair:
        payload = build_payload(working, args.dry_run)

    run_install(working, payload, args.dry_run)

    if args.no_hook:
        _log("SKIP", "未安装自动补回钩子（下次官方更新需要重跑本脚本）")
    else:
        install_hook(working, args.dry_run)

    if not args.dry_run:
        _log("NEXT", "重启 ok-ap 才生效；面板「自动小游戏」里应出现「奇波好伙伴」开关")
        _log("NEXT", "首次进局看日志有没有「一次排出 N 对」，那行是识别是否正常的判据")


if __name__ == "__main__":
    main()
