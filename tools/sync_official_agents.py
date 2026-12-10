"""同步官方 ok-ap 仓库根目录的 AGENTS.md（项目级强制规则）。

AGENTS.md 开头写着「项目级强制规则。每次会话开始必须读取并遵守。」，
所以这里留一份逐字快照 + 内容指纹，开工前跑一次就知道官方有没有改。

用法：
    python tools/sync_official_agents.py --check   # 只比对指纹，有更新退出码 1
    python tools/sync_official_agents.py           # 有更新就下载覆盖，并打印章节变化

退出码：0 已是最新（或已更新） / 1 有更新（仅 --check） / 2 拉取失败

本机 git 传不到 github.com，`gh api` 是稳的，所以走 API 而不是 git fetch。
注意：快照只由本脚本写，勿手改 —— 手改会让指纹对不上，失去「官方改了我能发现」的意义。
"""

from __future__ import annotations

import base64
import difflib
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "docs" / "official" / "AGENTS.md"
STATE = ROOT / "docs" / "official" / "SYNC.json"

UPSTREAM_REPO = "longer-sausage/ok-ap"
UPSTREAM_BRANCH = "main"
UPSTREAM_PATH = "AGENTS.md"
CST = timezone(timedelta(hours=8))


def _gh_json(endpoint: str) -> dict:
    """调 gh api，返回解析后的 JSON。失败抛 RuntimeError。"""
    try:
        proc = subprocess.run(
            ["gh", "api", endpoint],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"调用 gh 失败：{exc}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        raise RuntimeError(detail[-1] if detail else f"gh 退出码 {proc.returncode}")
    return json.loads(proc.stdout)


def fetch_upstream() -> tuple[str, bytes]:
    """取官方 main 上的 AGENTS.md，返回 (sha, 原始字节)。"""
    meta = _gh_json(f"repos/{UPSTREAM_REPO}/contents/{UPSTREAM_PATH}?ref={UPSTREAM_BRANCH}")
    raw = base64.b64decode(meta["content"])
    return str(meta["sha"]), raw


def load_state() -> dict:
    if not STATE.exists():
        return {}
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def local_text() -> str:
    if not SNAPSHOT.exists():
        return ""
    return SNAPSHOT.read_bytes().replace(b"\r\n", b"\n").decode("utf-8", "replace")


def headings(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.startswith("## ")]


def describe(old: str, new: str) -> None:
    """打印章节与正文的关键差异。"""
    old_heads, new_heads = headings(old), headings(new)
    added = [h for h in new_heads if h not in old_heads]
    removed = [h for h in old_heads if h not in new_heads]
    if added:
        print("  新增章节：" + "、".join(h[3:] for h in added))
    if removed:
        print("  删除章节：" + "、".join(h[3:] for h in removed))

    diff = list(
        difflib.unified_diff(
            old.splitlines(),
            new.splitlines(),
            fromfile="本地快照",
            tofile=f"官方 {UPSTREAM_BRANCH}",
            lineterm="",
            n=1,
        )
    )
    if not diff:
        print("  章节相同，正文也无差异（仅指纹变化？）")
        return
    body = [line for line in diff if line[:1] in "+-" and line[:3] not in ("+++", "---")]
    print(f"  正文变动 {len(body)} 行，前 40 行：")
    for line in diff[:40]:
        print("    " + line)


def main(argv: list[str]) -> int:
    check_only = "--check" in argv
    if any(arg in ("-h", "--help") for arg in argv):
        print(__doc__)
        return 0

    try:
        sha, raw = fetch_upstream()
    except RuntimeError as exc:
        print(f"拉取官方 AGENTS.md 失败：{exc}")
        return 2

    new_text = raw.replace(b"\r\n", b"\n").decode("utf-8", "replace")
    state = load_state()
    old_sha = str(state.get("sha", ""))
    old_text = local_text()

    print(f"官方 {UPSTREAM_REPO}@{UPSTREAM_BRANCH}/{UPSTREAM_PATH}")
    print(f"  官方 sha：{sha[:10]}  {len(raw)} B")
    if old_sha:
        print(f"  本地 sha：{old_sha[:10]}  快照 {len(old_text)} 字符")
    else:
        print("  本地 sha：（无快照）")

    if old_sha == sha and SNAPSHOT.exists():
        print("已是最新，无需更新。")
        return 0

    if check_only:
        print("⚠ 官方已更新，请跑一遍（不带 --check）落盘快照，并同步项目记忆。")
        describe(old_text, new_text)
        return 1

    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT.write_bytes(new_text.encode("utf-8"))
    STATE.write_text(
        json.dumps(
            {
                "upstream": UPSTREAM_REPO,
                "branch": UPSTREAM_BRANCH,
                "path": UPSTREAM_PATH,
                "sha": sha,
                "size": len(raw),
                "fetched_at": datetime.now(CST).isoformat(timespec="seconds"),
                "note": "官方原文快照，只由 tools/sync_official_agents.py 更新，勿手改",
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )

    print(f"已更新快照：{SNAPSHOT.relative_to(ROOT)}")
    if old_text:
        describe(old_text, new_text)
    print("下一步：把这次变化落到 .workbuddy/memory/MEMORY.md 的「官方 AGENTS.md」一节。")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
