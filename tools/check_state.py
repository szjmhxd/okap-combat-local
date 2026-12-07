"""体检：本地覆盖层是否还在生效。

判断依据是仓库 `src/`（权威副本）与 ok-ap 的 `working/src/` 是否逐字节一致。
官方发版后会重写 `working/src/`，一旦不一致就说明本地逻辑被覆盖了。

用法：
    python tools/check_state.py              # 体检
    python tools/check_state.py --write      # 生成/更新 local_baseline.json
    python tools/check_state.py --verbose    # 列出每个文件

应用目录默认 C:/Game-OneDragon/ok-ap/data/apps/ok-ap，
可用环境变量 OKAP_APP_DIR 或 --app-dir 覆盖。
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BASELINE_PATH = Path(__file__).resolve().parent / "local_baseline.json"


def _detect_app_dir() -> Path:
    """环境变量优先，其次「仓库同级/上一级」的安装目录，最后退回旧路径。"""
    env = os.environ.get("OKAP_APP_DIR")
    if env:
        return Path(env)
    for cand in (
        REPO.parent / "data" / "apps" / "ok-ap",          # 仓库放在安装目录里时自动命中
        Path(r"C:/Game-OneDragon/AzurPromilia/ok-ap/data/apps/ok-ap"),
        Path(r"C:/Game-OneDragon/蓝色星原/ok-ap/data/apps/ok-ap"),
        Path(r"C:/Game-OneDragon/ok-ap/data/apps/ok-ap"),  # 旧位置，兜底
    ):
        if (cand / "python" / "Lib" / "site-packages").is_dir():
            return cand
    return Path(r"C:/Game-OneDragon/ok-ap/data/apps/ok-ap")


DEFAULT_APP_DIR = _detect_app_dir()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def count_lines(path: Path) -> int:
    try:
        return len(path.read_text(encoding="utf-8", errors="replace").splitlines())
    except OSError:
        return -1


def repo_files() -> list[Path]:
    return sorted(p for p in (REPO / "src").rglob("*.py") if "__pycache__" not in p.parts)


def build_baseline() -> dict:
    files = {}
    for path in repo_files():
        rel = path.relative_to(REPO).as_posix()
        files[rel] = {"sha256": sha256(path), "lines": count_lines(path)}
    return {"generated_at": __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "files": files}


def restore_baseline_versions() -> set[str]:
    """从补丁器源码里读出当前放行的官方版本集合。"""
    source = (REPO / "patches" / "ok_ap_autopatch.py").read_text(encoding="utf-8", errors="replace")
    match = re.search(r"_RESTORE_BASELINE\s*=\s*\{([^}]*)\}", source)
    if not match:
        return set()
    return set(re.findall(r"['\"]([^'\"]+)['\"]", match.group(1)))


def app_version(app_dir: Path) -> str:
    meta = app_dir / "app.json"
    if not meta.exists():
        return ""
    try:
        return str(json.loads(meta.read_text(encoding="utf-8")).get("current_version", ""))
    except (OSError, ValueError):
        return ""


def last_restore_log(app_dir: Path) -> str:
    log = app_dir / "working" / "logs" / "ok-ap-autopatch.log"
    if not log.exists():
        return "(无日志)"
    lines = [ln for ln in log.read_text(encoding="utf-8", errors="replace").splitlines() if "startup check" in ln]
    return lines[-1].strip() if lines else "(无 startup check 记录)"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true", help="生成/更新 local_baseline.json")
    parser.add_argument("--verbose", action="store_true", help="列出每个文件")
    parser.add_argument("--app-dir", default=str(DEFAULT_APP_DIR))
    args = parser.parse_args()

    if args.write:
        data = build_baseline()
        BASELINE_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已写入 {BASELINE_PATH.name}：{len(data['files'])} 个文件（{data['generated_at']}）")
        return 0

    app_dir = Path(args.app_dir)
    working = app_dir / "working"
    if not working.exists():
        print(f"找不到应用目录：{working}", file=sys.stderr)
        return 2

    if BASELINE_PATH.exists():
        baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    else:
        baseline = build_baseline()
        print("（未找到 local_baseline.json，按仓库当前内容即时比对）\n")

    files: dict = baseline["files"]
    same, diff, missing = [], [], []
    for rel, meta in sorted(files.items()):
        target = working / rel
        if not target.exists():
            missing.append(rel)
        elif sha256(target) == meta["sha256"]:
            same.append(rel)
        else:
            diff.append((rel, meta["lines"], count_lines(target)))

    version = app_version(app_dir)
    allowed = restore_baseline_versions()
    version_ok = version in allowed

    print(f"应用目录：{app_dir}")
    print(f"当前版本：{version or '(读不到)'}   基线放行：{', '.join(sorted(allowed)) or '(空)'}")
    print(f"版本闸门：{'放行（会自动还原）' if version_ok else '拦截（本地逻辑不会还原）'}")
    print(f"最近还原：{last_restore_log(app_dir)}")
    print()

    total = len(files)
    print(f"比对 {total} 个文件：一致 {len(same)}  ·  不一致 {len(diff)}  ·  缺失 {len(missing)}")

    if diff:
        print("\n=== 已被覆盖（官方版本替换了本地实现）===")
        for rel, expect, actual in diff:
            state = "我们的是空文件？" if expect <= 0 else ("比本地短" if actual < expect else "比本地长")
            print(f"  {rel:<44} 本地 {expect:>4} 行 → 当前 {actual:>4} 行（{state}）")
    if missing:
        print("\n=== 缺失（官方更新删除了本地新增文件）===")
        for rel in missing:
            print(f"  {rel}")

    if not diff and not missing:
        print("\n本地覆盖层完整生效。")
    else:
        print("\n处理建议：确认官方改动范围后把版本加入 _RESTORE_BASELINE，再跑 python deploy.py。")

    if args.verbose:
        print("\n=== 全部文件 ===")
        for rel in same:
            print(f"  ok    {rel}")
    return 0 if not diff and not missing and version_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
