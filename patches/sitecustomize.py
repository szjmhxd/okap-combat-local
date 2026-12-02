"""ok-ap 启动自动补丁钩子。

每次 Python 解释器启动时运行。本钩子只在检测到 ok-ap 的任务脚本
（src/tasks/onetime/commission_daily_task.py）存在时才工作，通过
sys.meta_path 钩子在 commission_daily_task 模块被 import 前应用本地修复。

设计要点：
- 位于 python/Lib/site-packages/，ok-ap 自动更新只覆盖 working 目录，
  不会删除本文件。
- 全部补丁均为幂等：先检测「已打补丁」标记，再检测官方原始代码锚点，
  两者都不满足（说明官方已修复或代码结构变化）则跳过，避免误改。
- 任何异常都被吞掉并写入日志，绝不影响 ok-ap 正常启动。
"""
import sys
import os

# 只在 ok-ap 的解释器里工作（ interpreters in other projects must be unaffected）
_HERE = os.path.dirname(os.path.abspath(__file__))
# site-packages -> Lib -> python -> ok-ap (data/apps/ok-ap)
_APP_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
_WORKING = os.path.join(_APP_ROOT, "working")
_TARGET = os.path.join(_WORKING, "src", "tasks", "onetime", "commission_daily_task.py")

if os.path.isfile(_TARGET):
    try:
        import ok_ap_autopatch  # noqa: E402
        ok_ap_autopatch.install(_WORKING)
    except Exception:
        pass
