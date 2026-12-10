"""把「奇波好伙伴」装进指定的 ok-ap 运行目录（幂等，可反复跑）。

为什么单独写这个脚本，而不走 `patches/ok_ap_autopatch.py` 的一键还原：

- 那份 autopatch 的 `_RESTORE_FILES` 里还带着 `combat/*` 和 20 个 `char/*`。
  v0.10.1 的官方 `auto_combat_task.py` 会给 `Combat(...)` 传 `flash_settings`，
  我们那份 `Combat.__init__` 没有这个参数 → 直接 TypeError；角色也已被官方
  改成插件化薄壳，整包回滚会连带打回。所以**不能整包还原**。
- 奇波是纯新增（三个文件官方没有）+ 五条字符串锚点，不需要碰任何官方逻辑。

用法（在仓库根目录执行）：

    python tools/install_kibo.py                  # 自动找运行目录
    python tools/install_kibo.py --target <working 目录>
    python tools/install_kibo.py --dry-run        # 只看会改什么
    python tools/install_kibo.py --skip-config     # 不动配置文件

做完要重启 ok-ap 才生效：Python 已经把旧模块加载进内存了。
"""

import argparse
import importlib.util
import json
import os
import shutil
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 官方更新只覆盖 working/，所以这三个文件下次更新会消失——重跑本脚本即可
KIBO_FILES = [
    os.path.join("src", "image", "kibo_pair_detector.py"),
    os.path.join("src", "image", "kibo_pair_solver.py"),
    os.path.join("src", "tasks", "trigger", "auto_kibo_pair_task.py"),
]
ASSET_DIR = os.path.join("assets", "kibo_pair")

# 新安装的默认候选位置（按顺序找第一个带 main.py 的）
CANDIDATES = [
    os.path.join(REPO, "..", "..", "okap-god", "ok-ap", "data", "apps", "ok-ap", "working"),
    os.path.join(REPO, "..", "data", "apps", "ok-ap", "working"),
]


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
    """确认这里确实是 ok-ap 的运行目录，别把文件拷到别处。"""
    trigger = os.path.join(working, "src", "tasks", "trigger", "auto_minigame_task.py")
    if not os.path.isfile(trigger):
        raise SystemExit(
            f"目标不像 ok-ap 运行目录：找不到 {trigger}\n"
            f"用 --target 指定 <安装目录>/data/apps/ok-ap/working"
        )
    return trigger


def load_patch_module():
    """按路径加载 patches/ok_ap_autopatch.py，只取锚点，不执行它的 install()。"""
    path = os.path.join(REPO, "patches", "ok_ap_autopatch.py")
    spec = importlib.util.spec_from_file_location("_okap_patch_anchors", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def copy_files(working, dry_run):
    """拷三个 py + 模板库。返回 (拷了几个, 跳过几个)。"""
    copied = skipped = 0
    for rel in KIBO_FILES:
        src = os.path.join(REPO, rel)
        dst = os.path.join(working, rel)
        if not os.path.isfile(src):
            raise SystemExit(f"仓库里缺文件：{src}")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        same = os.path.isfile(dst) and open(src, "rb").read() == open(dst, "rb").read()
        if same:
            skipped += 1
            continue
        if dry_run:
            _log("PLAN", f"copy {rel}")
        else:
            shutil.copy2(src, dst)
            _log("COPY", rel)
        copied += 1

    asset_src = os.path.join(REPO, ASSET_DIR)
    asset_dst = os.path.join(working, ASSET_DIR)
    names = sorted(n for n in os.listdir(asset_src) if n.lower().endswith(".png"))
    if not dry_run:
        os.makedirs(asset_dst, exist_ok=True)
    for name in names:
        src = os.path.join(asset_src, name)
        dst = os.path.join(asset_dst, name)
        same = os.path.isfile(dst) and open(src, "rb").read() == open(dst, "rb").read()
        if same:
            skipped += 1
            continue
        if dry_run:
            _log("PLAN", f"copy {ASSET_DIR}/{name}")
        else:
            shutil.copy2(src, dst)
        copied += 1
    _log("OK", f"模板 {len(names)} 张")
    return copied, skipped


def apply_anchors(working, dry_run):
    """只打「奇波」那五条字符串锚点，幂等；锚点对不上就跳过并报出来。

    官方改了小游戏调度文件时，这里会 SKIP 而不是乱改——照日志补锚点即可，
    其它四条补丁不会被牵连。
    """
    module = load_patch_module()
    entries = [e for e in module._PATCHES if "kibo" in e[0]]
    if len(entries) != 5:
        _log("WARN", f"预期 5 条奇波锚点，实际 {len(entries)} 条——仓库里的补丁表变过？")

    applied = 0
    for name, rel, marker, old, new in entries:
        path = os.path.join(working, rel)
        if not os.path.isfile(path):
            _log("SKIP", f"{name}: 文件不存在 {rel}")
            continue
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()

        if marker in text:
            _log("DONE", f"{name}: 已打过")
            continue

        count = text.count(old)
        if count != 1:
            _log("SKIP", f"{name}: 锚点命中 {count} 处（官方改动了这段），需人工核对")
            continue

        if dry_run:
            _log("PLAN", f"patch {name}")
        else:
            # 官方的原文件先留一份，出问题能原地回退
            orig = path + ".okap-orig"
            if not os.path.isfile(orig):
                shutil.copy2(path, orig)
                _log("BACKUP", f"{os.path.basename(path)}.okap-orig")
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text.replace(old, new, 1))
            _log("PATCH", name)
        applied += 1

    return applied


def kibo_defaults():
    """从任务类里读默认配置，避免在脚本里重复抄一遍键和默认值。"""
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


def ensure_config(working, dry_run):
    """把玩法开关和参数补进 AutoMinigameTask.json（已有的值一律不动）。"""
    path = os.path.join(working, "configs", "AutoMinigameTask.json")
    if not os.path.isfile(path):
        _log("SKIP", "没有 AutoMinigameTask.json，跳过配置")
        return 0

    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    added = {}
    # 玩法开关：调度分支读 self.config["奇波好伙伴"]，缺键会 KeyError
    if "奇波好伙伴" not in data:
        added["奇波好伙伴"] = True

    # 参数键全部补上：不补也能跑（有默认值），但面板里看不到、也没法改
    for key, value in kibo_defaults().items():
        if key not in data:
            added[key] = value

    if not added:
        _log("DONE", "配置已齐")
        return 0

    if dry_run:
        _log("PLAN", f"配置补 {len(added)} 个键（{', '.join(list(added)[:4])} …）")
        return len(added)

    data.update(added)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=4)
        f.write("\n")
    _log("CONFIG", f"补 {len(added)} 个键（未覆盖任何已存值）")
    return len(added)


def snapshot(working):
    """改动前把要动的文件存一份，出问题能整份回退。"""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dst = os.path.join(working, "logs", "kibo-install", stamp)
    for rel in KIBO_FILES + [os.path.join("src", "tasks", "trigger", "auto_minigame_task.py")]:
        src = os.path.join(working, rel)
        if not os.path.isfile(src):
            continue
        target = os.path.join(dst, rel)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copy2(src, target)
    _log("SNAPSHOT", dst)
    return dst


def main():
    parser = argparse.ArgumentParser(description="把奇波好伙伴装进 ok-ap 运行目录")
    parser.add_argument("--target", help="ok-ap 的 working 目录")
    parser.add_argument("--dry-run", action="store_true", help="只打印不落盘")
    parser.add_argument("--skip-config", action="store_true", help="不写 AutoMinigameTask.json")
    args = parser.parse_args()

    working = _norm(args.target) if args.target else find_target()
    if not working:
        raise SystemExit("没找到运行目录，请用 --target 指定")

    _log("TARGET", working)
    check_target(working)

    if not args.dry_run:
        snapshot(working)

    copied, skipped = copy_files(working, args.dry_run)
    applied = apply_anchors(working, args.dry_run)
    keys = 0 if args.skip_config else ensure_config(working, args.dry_run)

    _log(
        "SUMMARY",
        f"文件写入 {copied} / 已相同 {skipped}；锚点 {applied} 条；配置 {keys} 键"
        + ("（dry-run，未落盘）" if args.dry_run else ""),
    )
    if not args.dry_run:
        _log("NEXT", "重启 ok-ap 才会生效（旧模块已在内存里）")
        _log("NEXT", "首次进局请看一眼日志里有没有「一次排出 N 对」，那行是识别是否正常的判据")


if __name__ == "__main__":
    main()
