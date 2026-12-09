# 覆盖层仓库的 src 包标记。
#
# 仓库此前没有 __init__.py（纯命名空间包），跑单测时若把官方 working/ 挂上
# PYTHONPATH（为了 import ok），官方 working/src/__init__.py 是常规包，
# 按 Python 导入规则会整个劫持 src —— 测到的是官方代码而不是本仓库代码，
# 表现为「本地明明有 require_hud，测试却说没有」这种灵异失败。
# 补上本文件后本仓库成为常规包，且 sys.path[0]（cwd）在前，导入回归本仓库。
