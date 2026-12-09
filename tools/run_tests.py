"""在「官方 working/src + 本仓库覆盖层」的合并树里跑单测。

背景：本仓库是纯覆盖层 —— 只存我们改过的文件，官方 working/src 才是完整代码树
（team_portraits / base_scheduler / element_marks 等我们没动过的模块都在那边）。
于是两种朴素跑法都不对：
  * 只在仓库根跑：覆盖层文件 import 官方独有模块 → ModuleNotFoundError；
  * 把 working 挂上 sys.path：官方 working/src/__init__.py 是常规包，会整个
    劫持 src 包（见 src/__init__.py 里的注释），测到的是官方代码。

本脚本按 ok_ap_autopatch 的还原语义搭一棵一次性合并树（在仓库根，已 gitignore）：
    _merged/src    = working/src 全量镜像（剔 __pycache__） + deploy.FILES 盖章
    _merged/assets = deploy.ASSET_DIRS（检测器按 __file__ 相对定位模板图）
然后 cwd=_merged、PYTHONPATH=working（只为 import ok 框架）跑 unittest。
测试文件与样本图直接用仓库里的 tests/、samples/（按 parents[1] 定位，不进合并树）。

用法（必须用 ok-ap 自带 python，系统 python 没有 cv2/numpy）：
    <app>/python/python.exe tools/run_tests.py                 # 全量
    <app>/python/python.exe tools/run_tests.py -p "test_kibo*" # 按文件名过滤
    <app>/python/python.exe tools/run_tests.py test_kibo_pair_solver.KiboSolverTest.test_x
"""
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import deploy  # noqa: E402  复用应用目录探测、FILES 与 ASSET_DIRS 清单

APP = deploy.DEFAULT_APP
WORKING = os.path.join(APP, "working")
MERGED = os.path.join(ROOT, "_merged")
TESTS = os.path.join(ROOT, "tests")


def _mirror(src_dir, dst_dir):
    """全量镜像一个目录（剔除 pycache），先清后拷，保证官方更新能进来。"""
    if os.path.isdir(dst_dir):
        shutil.rmtree(dst_dir)
    shutil.copytree(
        src_dir, dst_dir, ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
    )


def build():
    working_src = os.path.join(WORKING, "src")
    if not os.path.isdir(working_src):
        print(f"[FAIL] 找不到官方代码树：{working_src}")
        return 1

    # 1) 官方 working/src 全量镜像
    _mirror(working_src, os.path.join(MERGED, "src"))

    # 2) 覆盖层盖章（与 ok_ap_autopatch 还原同语义：仓库文件覆盖官方同名文件）
    n = 0
    for rel in deploy.FILES:
        src = os.path.join(ROOT, rel.replace("/", os.sep))
        if not os.path.isfile(src):
            print(f"[SKIP] 仓库缺少 {rel}")
            continue
        dst = os.path.join(MERGED, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)
        n += 1

    # 3) 资源目录（检测器用 __file__ 相对定位 assets/kibo_pair）
    m = 0
    for rel in deploy.ASSET_DIRS:
        src_dir = os.path.join(ROOT, rel.replace("/", os.sep))
        if not os.path.isdir(src_dir):
            print(f"[SKIP] 仓库缺少资源目录 {rel}")
            continue
        dst_dir = os.path.join(MERGED, rel.replace("/", os.sep))
        if os.path.isdir(dst_dir):
            shutil.rmtree(dst_dir)
        shutil.copytree(
            src_dir, dst_dir, ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
        )
        m += 1

    print(f"[OK] 合并树就绪：官方 src + 覆盖层 {n} 文件 + 资源 {m} 目录 -> {MERGED}")
    return 0


def main():
    args = sys.argv[1:]
    if build():
        return 1

    env = os.environ.copy()
    # ok 框架从官方 working 来；tests 目录让点名运行（unittest test_x.Y.z）可导入。
    env["PYTHONPATH"] = os.pathsep.join(
        [TESTS, WORKING] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else [])
    )
    if args and not args[0].startswith("-"):
        cmd = [sys.executable, "-m", "unittest", *args]
    else:
        # discover 的 -s 用绝对路径，unittest 会把 tests/ 插到 sys.path 供模块导入。
        cmd = [sys.executable, "-m", "unittest", "discover", "-s", TESTS, *args]
    # cwd 必须是合并树：sys.path[0] 才会指向 _merged/src，官方+覆盖层在这里合体。
    return subprocess.call(cmd, cwd=MERGED, env=env)


if __name__ == "__main__":
    raise SystemExit(main())
