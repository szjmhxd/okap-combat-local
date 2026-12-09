"""阿比 / 艾妮丝 / 夏儿：角色机制驱动的三段轮换。

`chars` 只声明「这三名角色分别换成哪套打法」，书写顺序与实机槽位无关：
槽位由「角色管理」里的头像绑定识别，覆盖按稳定类名（Abby / Anais / Shalle）匹配。
"""

from .rotation import AbbyPlan, AnaisPlan, OkapScheduler, ShallePlan

META = {
    "name": "阿比艾妮丝夏儿",
    "scheduler": OkapScheduler,
    "chars": (AbbyPlan, AnaisPlan, ShallePlan),
}
