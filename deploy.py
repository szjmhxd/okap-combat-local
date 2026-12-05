"""把本地战斗逻辑 + 补丁器部署到 ok-ap 安装目录。

用途：ok-ap 被重装 / 换机器 / site-packages 被清空后，一条命令恢复：
  python deploy.py [ok-ap 应用目录]

默认应用目录：C:/Game-OneDragon/ok-ap/data/apps/ok-ap
做的事：
  1. 仓库 src/ 下的 11 个文件 -> python/Lib/site-packages/ok_ap_restore_payload/src/
  2. patches/ok_ap_autopatch.py -> python/Lib/site-packages/ok_ap_autopatch.py
  3. patches/sitecustomize.py -> python/Lib/site-packages/sitecustomize.py
被覆盖的旧文件会先存 .bak-<时间戳>。

部署完成后，每次 ok-ap 启动时 payload 会自动写回 working/src（版本命中基线时）。
"""
import os
import sys
import shutil
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_APP = r"C:/Game-OneDragon/ok-ap/data/apps/ok-ap"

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
