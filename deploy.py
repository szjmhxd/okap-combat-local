"""把本地战斗逻辑 + 补丁器部署到 ok-ap 安装目录。

用途：ok-ap 被重装 / 换机器 / site-packages 被清空后，一条命令恢复：
  python deploy.py [ok-ap 应用目录]

默认应用目录：按下列顺序自动探测，取第一个存在 site-packages 的
  1. 环境变量 OKAP_APP_DIR
  2. 本仓库上一级目录下的 data/apps/ok-ap（仓库放在安装目录里时自动命中）
  3. C:/Game-OneDragon/AzurPromilia/ok-ap/data/apps/ok-ap
  4. C:/Game-OneDragon/蓝色星原/ok-ap/data/apps/ok-ap
  5. C:/Game-OneDragon/ok-ap/data/apps/ok-ap（旧位置，兜底）
也可直接传参覆盖：python deploy.py <ok-ap 应用目录>
做的事：
  1. 仓库 src/ 下的文件 -> python/Lib/site-packages/ok_ap_restore_payload/src/
  2. patches/ok_ap_autopatch.py -> python/Lib/site-packages/ok_ap_autopatch.py
  3. patches/sitecustomize.py -> python/Lib/site-packages/sitecustomize.py
  4. ASSET_DIRS 里的模板/资源 -> working/assets/<同名目录>/
被覆盖的旧文件会先存 .bak-<时间戳>。

部署完成后，每次 ok-ap 启动时 payload 会自动写回 working/src（版本命中基线时）。
"""
import os
import sys
import shutil
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
_APP_CANDIDATES = [
    os.environ.get("OKAP_APP_DIR") or "",
    os.path.join(os.path.dirname(HERE), "data", "apps", "ok-ap"),  # 仓库与安装目录同级
    r"C:/Game-OneDragon/AzurPromilia/ok-ap/data/apps/ok-ap",        # 2026-12-07 15:27 起的安装位置
    r"C:/Game-OneDragon/蓝色星原/ok-ap/data/apps/ok-ap",             # 12-07 14:4x 的过渡位置
    r"C:/Game-OneDragon/ok-ap/data/apps/ok-ap",                      # 旧位置，兜底
]
_APP_CANDIDATES = [p for p in _APP_CANDIDATES if p]
DEFAULT_APP = next(
    (p for p in _APP_CANDIDATES if os.path.isdir(os.path.join(p, "python", "Lib", "site-packages"))),
    _APP_CANDIDATES[0],
)

FILES = [
    # 角色打法模板（按战斗定位标签分档），必须排在其它 char 之前拷。
    "src/char/_roles.py",
    "src/char/base_char.py",
    # 按战斗定位总表重写的 20 个角色（官方 4 个：涂山小玉/米砂/末音/米蒂不动）。
    "src/char/abby.py",
    "src/char/anais.py",
    "src/char/cathbelle.py",
    "src/char/faridah.py",
    "src/char/han_youyou.py",
    "src/char/katalua.py",
    "src/char/lan_xiangzi.py",
    "src/char/lily.py",
    "src/char/luoqing.py",
    "src/char/luruka.py",
    "src/char/maple.py",
    "src/char/minamoto_chiyo.py",
    "src/char/nono.py",
    "src/char/peipei.py",
    "src/char/pengpeng.py",
    "src/char/ruby.py",
    "src/char/shalle.py",
    "src/char/starborn.py",
    "src/char/symphoria.py",
    "src/char/terara.py",
    "src/combat/combat.py",
    "src/combat/combat_state.py",
    "src/combat/default_scheduler.py",
    "src/combat/activity.py",
    "src/combat/frame_recorder.py",
    "src/image/combat_hud.py",
    "src/image/attack_flash.py",
    # 私有工具：雷达采样（逐锚点传送 + 按 V 截图）
    "src/tasks/onetime/radar_sample_task.py",
    # 私有工具：雷达狩猎（逐点扫描 + 命中即暂停通知）
    "src/tasks/onetime/radar_hunt_task.py",
    # 私有玩法：奇波好伙伴（连连看）检测 / 求解 / 自动消除
    "src/image/kibo_pair_detector.py",
    "src/image/kibo_pair_solver.py",
    "src/tasks/trigger/auto_kibo_pair_task.py",
]

# 需要随代码一起铺到 working/ 的资源目录（模板图等，不在 payload 还原范围内）
ASSET_DIRS = [
    "assets/kibo_pair",
]


def main():
    app = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_APP
    app = os.path.abspath(app)
    sp = os.path.join(app, "python", "Lib", "site-packages")
    payload = os.path.join(sp, "ok_ap_restore_payload")
    if not os.path.isdir(sp):
        print(f"[FAIL] 找不到 site-packages：{sp}")
        return 1

    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    n = 0
    for rel in FILES:
        src = os.path.join(HERE, rel.replace("/", os.sep))
        if not os.path.isfile(src):
            print(f"[SKIP] 仓库缺少 {rel}")
            continue
        dst = os.path.join(payload, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)
        n += 1
    print(f"[OK] payload 写入 {n} 个文件 -> {payload}")

    working = os.path.join(app, "working")
    for rel in ASSET_DIRS:
        src_dir = os.path.join(HERE, rel.replace("/", os.sep))
        if not os.path.isdir(src_dir):
            print(f"[SKIP] 仓库缺少资源目录 {rel}")
            continue
        dst_dir = os.path.join(working, rel.replace("/", os.sep))
        os.makedirs(dst_dir, exist_ok=True)
        copied = 0
        for name in os.listdir(src_dir):
            if not name.lower().endswith((".png", ".json")):
                continue
            shutil.copyfile(os.path.join(src_dir, name), os.path.join(dst_dir, name))
            copied += 1
        print(f"[OK] 资源 {copied} 个 -> {dst_dir}")

    for name in ("ok_ap_autopatch.py", "sitecustomize.py"):
        src = os.path.join(HERE, "patches", name)
        dst = os.path.join(sp, name)
        if not os.path.isfile(src):
            print(f"[SKIP] 仓库缺少 patches/{name}")
            continue
        if os.path.isfile(dst):
            shutil.copyfile(dst, f"{dst}.bak-{ts}")
        shutil.copyfile(src, dst)
        print(f"[OK] {name} -> {dst}")

    print("\n完成。重启 ok-ap 后生效；若 app 版本已升级，记得更新")
    print("ok_ap_autopatch.py 里的 _RESTORE_BASELINE。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
