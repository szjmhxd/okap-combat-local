"""战斗态标记。

自动疾跑这类触发器跑在独立的键盘监听线程里，拿不到 Combat 实例，但它们必须知道
「现在在打架」——否则长按 Shift 注入的冲刺会把闪避吃掉。这里放一份进程内共享标记，
由 Combat 在入战/脱战时翻动，读取端保持无锁（只读一个 bool，最坏晚一帧）。
"""

from __future__ import annotations

_active = False


def set_combat_active(active: bool) -> None:
    """由 Combat 在入战、脱战时调用。"""
    global _active
    _active = bool(active)


def combat_active() -> bool:
    """战斗外触发器用这个判断要不要退让。"""
    return _active
