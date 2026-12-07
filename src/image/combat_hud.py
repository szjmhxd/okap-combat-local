"""战斗 HUD。所有坐标均为 1920×1080 游戏客户区的逻辑坐标。"""

import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from ok import Logger

from src.image.team_portraits import valid_frame

_logger = Logger.get_logger(__name__)

# 首领血条宽度（逻辑像素）。官方 v0.9.3 起 route/shiny_scheduler.py 会
# `from src.image.combat_hud import BOSS_BAR_WIDTH`，本地层必须导出该常量。
BOSS_BAR_WIDTH = 610



def hud_crop(frame, left, top, right, bottom):
    height, width = frame.shape[:2]
    region = frame[round(top * height / 1080):round(bottom * height / 1080),
                   round(left * width / 1920):round(right * width / 1920), :3]
    size = (right - left, bottom - top)
    if region.shape[:2] == size[::-1]:
        return region
    return cv2.resize(region, size, interpolation=cv2.INTER_LINEAR)


def _has_challenge_timer(frame):
    # MM:SS 的四个白色数字，同一基线，中央留出冒号。左侧文字随游戏语言变化。
    timer = hud_crop(frame, 835, 146, 1085, 197)
    white = cv2.inRange(cv2.cvtColor(timer, cv2.COLOR_BGR2HSV), (0, 0, 177), (180, 62, 255))
    stats = cv2.connectedComponentsWithStats(white)[2][1:]
    digits = sorted((x, x + w) for x, y, w, h, area in stats
                    if 14 <= y <= 21 and 3 <= w <= 14 and 13 <= h <= 20 and area >= 16)
    for a, b, c, d in zip(digits, digits[1:], digits[2:], digits[3:]):
        if 1 <= b[0] - a[1] <= 8 and 7 <= c[0] - b[1] <= 17 and 1 <= d[0] - c[1] <= 8:
            return True
    return False


def _has_health_gradient(strip):
    # 小怪血条上沿浅红、下沿深红，两条色带横贯同一段。
    # 小玉挥扇的粉色弧光和扇缘都能形成红色横线，但没有这对色带。
    b, g, r = cv2.split(strip.astype(np.int16))
    red = (abs(g - b) < 25) & (r - g > 65)
    light = red & (r > 214) & (g >= 105)
    dark = red & (r > 182) & (g < 105) & (r - g > 116)
    light_rows = np.flatnonzero(light.mean(axis=1) > .55)
    dark_rows = np.flatnonzero(dark.mean(axis=1) > .55)
    if light_rows.size and dark_rows.size and light_rows[0] < dark_rows[-1]:
        return True
    # 镜头随攻击倾斜时，两条色带不再水平。此时要求几乎每列都上浅下深。
    paired = np.logical_or.accumulate(light, axis=0) & dark
    return bool(paired.any(axis=0).mean() > .90)


def _has_enemy_bar(frame):
    # 小怪头顶、首领画面上方的红色血条。横向开运算去掉角色、伤害数字和粒子。
    # v0.8.1：短横核 + 血条色带校验，修掉小玉挥扇粉色弧光被当成血条的问题。
    origin_x, origin_y = 120, 50
    region = hud_crop(frame, origin_x, origin_y, 1800, 900)
    small = cv2.resize(region, (840, 425), interpolation=cv2.INTER_AREA)
    b, g, r = cv2.split(small.astype(np.int16))
    red = ((r > 177) & (r - g > 98) & (r - b > 95) & (abs(g - b) < 34)).astype(np.uint8)
    # 短横核保留轻微倾斜的细血条，再按整段的宽度、长宽比和填充颜色确认。
    bars = cv2.morphologyEx(red, cv2.MORPH_OPEN, np.ones((1, 7), np.uint8))
    for x, y, w, h, _ in cv2.connectedComponentsWithStats(bars)[2][1:]:
        if w < max(24, 5 * h):
            continue
        # 在缩小前的区域核对颜色，保留远处血条仅一像素的亮边。
        left, top, right, bottom = 2 * x, 2 * y, 2 * (x + w), 2 * (y + h)
        # 首领血条固定在画面顶部，金红色填充的绿色分量高于蓝色。
        if 90 <= origin_y + top <= 108 and 640 <= origin_x + left <= 1265:
            tint = g[y:y+h, x:x+w] - b[y:y+h, x:x+w]
            if np.median(tint) > 10:
                return True
        strip = region[max(0, top - 2):bottom + 2, left:right]
        if _has_health_gradient(strip):
            return True
    return False


def challenge_timer_visible(frame):
    """左上挑战倒计时（MM:SS）是否可见，副本战斗期间常驻。"""
    return valid_frame(frame) and _has_challenge_timer(frame)


def enemy_bar_visible(frame):
    """画面上是否能看到敌方血条（首领或小怪）。"""
    return valid_frame(frame) and _has_enemy_bar(frame)


def battle_visible(frame):
    # v0.9.3：残血首领的红条可能只剩几个像素，扣血闪光还会把它完全盖住。
    # 此时外框仍然可见，所以首领血条本身也要算作「战斗还在」。
    return valid_frame(frame) and (
        _boss_bar(frame) is not None or _has_challenge_timer(frame) or _has_enemy_bar(frame))


def on_foot_attack_visible(frame):
    """步行普攻下方的鼠标图标。左键和底部为白色，右键为蓝色。

    官方 v0.9.2 新增：src/route/navigation.py 用它判断「步行 + 已进战斗」，
    本地层必须同步实现，否则导航模块 import 失败。
    """
    if not valid_frame(frame):
        return False
    icon = hud_crop(frame, 1444, 1035, 1458, 1050)
    white = icon.min(axis=2)
    blue, green, red = icon[2:7, 8:12].mean(axis=(0, 1))
    return bool(white[3:10, 2:5].mean() > 185 and white[10:13, 3:11].mean() > 185
                and blue > 175 and blue - red > 45 and green > red + 20)


@dataclass(frozen=True)
class BossState:
    fury: bool = False
    can_break_shield: bool = False
    broken: bool = False


# 金盾 60×60 与下方键帽。键帽里是 F：上横、中横、竖笔三段。
_PROMPT_ICON = (1033, 420, 1093, 480)
_PROMPT_KEYCAP = (1052, 500, 1076, 519)
# 最近 8 帧内的命中强度：0 无 / 1 弱 / 2 强。强命中单帧即按，弱命中要攒 3 帧。
_PROMPT_WINDOW = 8
_PROMPT_WEAK_HITS = 3
# 留图预算分开算：认到的提示优先，near 只留少量反例，免得把配额吃光（踩过）。
_PROMPT_SNAPS = 12
_NEAR_SNAPS = 6

_shield_recent: list[int] = []
_last_shield_log = 0.0
_last_stats = (0.0, 0.0, 0.0, 0.0)
_snap_at = 0.0
_snap_counts = {"prompt": 0, "near": 0}


def _keycap_f(key):
    """F 的三段笔画亮度取最小值——只需一段亮就命中的话，飞过的亮斑会冒充 F。"""
    top = key[3:7, 10:15].mean(axis=1).max()
    mid = key[8:12, 10:14].mean(axis=1).max()
    stem = key[6:16, 8:10].mean()
    backdrop = (key[7:9, 11:15].mean() + key[12:16, 11:15].mean()) / 2
    return float(min(top, mid, stem)), float(backdrop)


def _shield_prompt(frame):
    """看到键帽里的 F 就算破盾提示，不再要求金盾先通过亮度筛选。

    金盾会被技能演出的暗角压暗（实测出现过 gold=0.89 而 bright=0.00），也可能被
    伤害数字、特效盖住，所以主判据只认键帽里 F 的三段笔画相对键帽底色的增益。

    两档：真键帽的笔画都在 224 以上、增益 38 上下；角色模型、刀光、精英 buff 图标
    这类假 F 最高只到 198 / 35（802 帧实测）。强命中单帧就按（延迟一帧），弱命中
    要 8 帧内攒够 3 帧，既不漏暗角里的暗提示，也不被单帧噪点带偏。
    """
    icon = hud_crop(frame, *_PROMPT_ICON)
    gold = cv2.inRange(cv2.cvtColor(icon, cv2.COLOR_BGR2HSV), (2, 65, 83), (34, 255, 255))
    bright_ratio = float(np.mean(icon.min(axis=2) > 194))
    gold_ratio = np.count_nonzero(gold) / gold.size
    strokes, backdrop = _keycap_f(hud_crop(frame, *_PROMPT_KEYCAP).min(axis=2))
    diff = strokes - backdrop
    strong = strokes >= 205 and diff >= 32
    # 金盾明显 + 键帽白 + F 略亮：F 笔画被特效糊住时亮度差会变小，放宽到 12。
    gated = bright_ratio >= .20 and gold_ratio >= .23 and strokes > 150 and diff > 12
    weak = gated or (strokes >= 145 and diff >= 22)
    _shield_recent.append(2 if strong else 1 if weak else 0)
    del _shield_recent[:-_PROMPT_WINDOW]
    hit = 2 in _shield_recent or sum(1 for level in _shield_recent if level) >= _PROMPT_WEAK_HITS
    _debug_shield(bright_ratio, gold_ratio, strokes, backdrop, strong, weak, hit)
    if hit:
        _snap_prompt(frame, "prompt")
    elif gold_ratio >= .45 or bright_ratio >= .30:
        # 金盾整片亮着却没读到 F：这才是要回看的反例，其余零碎特效不占配额。
        _snap_prompt(frame, "near")
    return hit


def last_prompt_stats() -> tuple[float, float, float, float]:
    """最近一帧的 (F 亮度, 键帽底色, 金盾占比, 白键帽占比)，用于把按 F 的日志对上数值。"""
    return _last_stats


def _debug_shield(bright_ratio, gold_ratio, strokes, backdrop, strong, weak, hit):
    """盾徽疑似出现时输出诊断，便于排查 F 未按下的原因（每秒最多一条）。"""
    global _last_shield_log, _last_stats
    _last_stats = (float(strokes), float(backdrop), float(gold_ratio), float(bright_ratio))
    if not (strong or weak or strokes - backdrop >= 12 or bright_ratio >= .10
            or gold_ratio >= .10):
        return
    now = time.time()
    if now - _last_shield_log < 1.0:
        return
    _last_shield_log = now
    _logger.info(f"shield_prompt: f={strokes:.0f} base={backdrop:.0f} gain={strokes - backdrop:.0f} "
                 f"icon bright={bright_ratio:.2f} gold={gold_ratio:.2f} "
                 f"strong={strong} weak={weak} hit={hit}")


def _snap_prompt(frame, tag: str):
    """留图供回看：prompt=已认到的提示，near=金盾亮着却没读到 F。

    存图会占战斗线程，所以缩到 960 宽再写盘；另外单存一张提示区的原始分辨率小图
    （约 200×180），阈值要照着它量，缩图上的键帽只有 6×5 像素看不出细节。
    """
    global _snap_at
    limit = _PROMPT_SNAPS if tag == "prompt" else _NEAR_SNAPS
    if _snap_counts[tag] >= limit:
        return
    now = time.time()
    if now - _snap_at < 1.0:
        return
    _snap_at = now
    try:
        from ok import og

        folder = Path(og.ok.screenshot.screenshot_folder) / "shield"
        folder.mkdir(parents=True, exist_ok=True)
        _snap_counts[tag] += 1
        stamp = time.strftime("%H%M%S")
        name = f"{tag}-{stamp}-{_snap_counts[tag]}"
        height, width = frame.shape[:2]
        small = frame if width <= 960 else cv2.resize(
            frame, (960, round(height * 960 / width)), interpolation=cv2.INTER_AREA)
        cv2.imwrite(str(folder / f"{name}.png"), small)
        crop = hud_crop(frame, 1000, 390, 1130, 545)
        cv2.imwrite(str(folder / f"{name}-crop.png"), crop)
    except Exception as exc:
        _logger.info(f"snap shield prompt failed: {exc}")


def _bar_edge_coverage(rim, inside, contrast):
    """外框亮线与内侧底色是否横贯整条边。

    v0.9.3：整条边必须用同一对扫描行比较；逐列各挑亮暗像素会把草地等细碎纹理
    拼成一条假横线，导致血条误判。
    """
    bright = rim[rim.mean(axis=1).argmax()]
    dark = inside[inside.mean(axis=1).argmin()]
    return np.mean(bright - dark > contrast)


def _boss_bar(frame):
    """首领血条区域；外框亮线与填充色都不满足时返回 None（被遮挡 / 不是首领）。"""
    if not valid_frame(frame):
        return None
    bar = hud_crop(frame, 655, 75, 655 + BOSS_BAR_WIDTH, 150)
    # 血条外框的上下亮线横贯画面，残血、扣血白条和背后的火焰都不改变它们的位置。
    gray = cv2.cvtColor(bar, cv2.COLOR_BGR2GRAY).astype(np.int16)
    if _bar_edge_coverage(gray[13:16], gray[16:18], 10) < .42:
        return None
    b, g, r = bar[22, :60].astype(np.int16).T
    red_fill = np.mean((r > 180) & (r - g > 80) & (r - b > 90)) > .70
    if not red_fill and _bar_edge_coverage(gray[31:34], gray[28:31], 12) < .64:
        return None
    return bar


def boss_health_width(frame):
    """首领血条中仍为红色的宽度（逻辑像素），遮挡或无法辨认时返回 None。

    官方 v0.9.2 新增：src/route/shiny_scheduler.py 用它判断首领是否已残血，
    本地层必须同步实现，否则路线模块 import 失败。
    """
    bar = _boss_bar(frame)
    if bar is None:
        return None
    b, g, r = cv2.split(bar[20:26].astype(np.int16))
    filled = (r > 180) & (r - g > 80) & (r - b > 90)
    return int(np.count_nonzero(filled.mean(axis=0) > .5)) or None


def read_boss_state(frame) -> BossState:
    if not valid_frame(frame):
        _shield_recent.clear()
        return BossState()
    bar = _boss_bar(frame)
    if bar is None:
        # 血条没识别到不等于没有破盾提示：委托小怪和不同 Boss 的血条样式可能不同。
        # 提示判据只看键帽里的 F，与血条无关，这里直接检测，避免因血条失配而漏按 F。
        return BossState(can_break_shield=_shield_prompt(frame))

    hue = cv2.cvtColor(bar, cv2.COLOR_BGR2HSV)
    orange = cv2.inRange(hue, (0, 94, 151), (32, 255, 255))
    # FURY 是架势条下的斜体橙字，血条两端上方同时燃起火焰。
    word = orange[55:72, 280:337]
    fury = (all(np.count_nonzero(section) > .18 * section.size for section in np.array_split(word, 4, axis=1))
            and all(np.mean(end > 0) > .13 for end in (orange[:15, :155], orange[:15, -155:])))

    # BREAK 的五个金色大写字母位于架势条正中。入场缩放和扫光可使个别笔画相连。
    badge = cv2.inRange(hue[38:49, 270:341], (2, 95, 162), (32, 255, 255))
    glyphs = cv2.connectedComponentsWithStats(badge)[2][1:]
    letters = [(x, x + w) for x, y, w, h, area in glyphs
               if y <= 2 and 4 <= w <= 20 and h >= 7 and 16 <= area <= 145]
    broken = len(letters) >= 3 and max(right for _, right in letters) - min(left for left, _ in letters) >= 34
    # 破盾字母出现时 F 已经没了，但仍要跑一次检测：否则连续帧计数会停在旧值上。
    prompt = _shield_prompt(frame)
    return BossState(fury=fury, can_break_shield=not broken and prompt, broken=bool(broken))


_RING_ANGLES = np.linspace(0, 2 * np.pi, 32, endpoint=False)
_RING_X = np.rint(40 + 36.5 * np.cos(_RING_ANGLES)).astype(int)
_RING_Y = np.rint(40 + 36.5 * np.sin(_RING_ANGLES)).astype(int)
_DIGIT_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))

# 队伍槽位的数字徽标：中心 (1859, 233 + 85 * index)，以徽标为中心取 40×40。
_ASSIST_CENTER_Y = 233
_ASSIST_SLOT_STEP = 85
_ASSIST_LEFT = 1839
_ASSIST_HALF = 20
_ASSIST_ARC_R = np.arange(11, 16)[:, None]
_ASSIST_ARC_A = np.linspace(0, 2 * np.pi, 24, endpoint=False)[None, :]
_ASSIST_ARC_Y = np.rint(_ASSIST_HALF + _ASSIST_ARC_R * np.sin(_ASSIST_ARC_A)).astype(int)
_ASSIST_ARC_X = np.rint(_ASSIST_HALF + _ASSIST_ARC_R * np.cos(_ASSIST_ARC_A)).astype(int)
_ASSIST_GRID_Y, _ASSIST_GRID_X = np.ogrid[-_ASSIST_HALF:_ASSIST_HALF, -_ASSIST_HALF:_ASSIST_HALF]
_ASSIST_CORE = (_ASSIST_GRID_X ** 2 + _ASSIST_GRID_Y ** 2) <= 36


def assist_ready(frame, index):
    """星协技是否就绪：数字徽标外圈亮成蓝紫星环，比平时的充能环亮一档并向外扩。

    就绪环与充能环的区别只在亮度，且技能演出会在屏幕四周压暗角，绝对阈值不可靠，
    所以比较「环带亮部的 90 分位」与「徽标中心底色的中位数」，用相对增益判断。
    """
    if not valid_frame(frame) or not 0 <= index < 3:
        return False
    top = _ASSIST_CENTER_Y + index * _ASSIST_SLOT_STEP - _ASSIST_HALF
    ring = hud_crop(frame, _ASSIST_LEFT, top, _ASSIST_LEFT + 2 * _ASSIST_HALF,
                    top + 2 * _ASSIST_HALF).max(axis=2)
    values = ring[_ASSIST_ARC_Y, _ASSIST_ARC_X]
    peak = float(np.percentile(values, 90))
    core = float(np.median(ring[_ASSIST_CORE]))
    return peak >= 150 and peak - core >= 70


def skill_ready(frame, key):
    if not valid_frame(frame):
        return False
    if key in ("r", "q"):
        # 能量满时整圈发白光；积蓄中的蓝色弧线和冷却数字都不会点亮整圈。
        x = 1840 if key == "r" else 1644
        ring = hud_crop(frame, x - 40, 946, x + 41, 1027)
        return np.count_nonzero(ring[_RING_Y, _RING_X].min(axis=1) > 166) >= 23

    # E 没有充能环。白顶帽提取深色描边内的细笔画，读到个位数时也能与明亮的技能图案分开。
    brightness = hud_crop(frame, 1719, 968, 1766, 1005).min(axis=2)
    strokes = cv2.morphologyEx(brightness, cv2.MORPH_TOPHAT, _DIGIT_KERNEL)
    # 小尺寸客户区重新采样后细笔画对比度下降，保留更亮的笔画中心。
    contrast, white = (40, 175) if frame.shape[0] < 1080 else (60, 155)
    digits = ((strokes > contrast) & (brightness > white)).astype(np.uint8)
    return not any(9 <= x <= 25 and 9 <= y <= 14 and 3 <= w <= 14 and 13 <= h <= 19
                   for x, y, w, h, _ in cv2.connectedComponentsWithStats(digits)[2][1:])
