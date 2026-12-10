"""奇波好伙伴（连连看式）自动消除，作为「自动小游戏」的第四个玩法。

策略是「先算完，再一口气点完」：
    进盘时截一帧 → 一次性排出整局的消除顺序（边算边模拟移除）
    → 按顺序连续点击，中途只在每 N 对复核一次 → 复核不过才重读画面重排。

这样每局只需要 5~8 帧截图（原来每对都要一帧），点击也不再走
「移动鼠标—点击—还原鼠标」那条慢路径（单次要多睡 1 秒），
所以一局 26 对从 80 秒级压到 10 秒级。计时是正计时且会超时，这很关键。

无解时才算「重置」——注意它是**新开一局**（换整张牌面），不是刷新同一张盘；
点之前一定先存一张截图到 logs/kibo_shots，留给人排查。连续识别不出可配对
图案就停手，避免空转。

和另外三个玩法一样，本类只做玩法实现，检测/调度由 AutoMinigameTask 统一负责。
"""

import random
import re
import time
from pathlib import Path

from src.image.kibo_pair_detector import KiboPairDetector
from src.image.kibo_pair_solver import grid_bounds, pairable_types, plan_all, type_counts

# 重复点同一对的容忍次数：超过就认为这一对识别错了，拉黑换下一对
PAIR_RETRY_LIMIT = 2


class KiboPairGameplayMixin:
    """奇波好伙伴：按连连看规则消牌。"""

    def _init_kibo_pair(self):
        self.default_config.update({
            # 同一对里两张牌的点击间隔（毫秒）。实测 120~260 偏快：两张牌几乎
            # 同一瞬间落下，游戏偶尔只认后一张，或者把上一对的消除动画打断。
            "_两击间隔下限(毫秒)": 250,
            "_两击间隔上限(毫秒)": 600,
            # 一对点完到下一对之间再随机停一下（毫秒）：完全均匀的节奏看着像
            # 机器，也容易压在消除动画上；这两段合起来约 0.6~1.1 秒一对。
            "_对间停顿下限(毫秒)": 180,
            "_对间停顿上限(毫秒)": 450,
            # 一对点完等消除落定的最短时间（秒）
            "_消除确认时长(秒)": 0.12,
            # 连续点几对复核一次画面（越小越稳、越大越快）
            "_校验间隔(对)": 5,
            # 一次最多排多少对（0 = 整局一次算完）
            "_一次规划上限(对)": 0,
            # 后台投消息点击：不移动系统光标。实测这游戏不认 WM_LBUTTONDOWN
            # （点了没反应），所以默认关；留着开关给以后别的玩法用。
            "_后台点击": False,
            "_点击按下时长(毫秒)": 8,
            # 真实鼠标点击时，挪到目标后等多久再按下（毫秒）
            "_鼠标移动等待(毫秒)": 25,
            # 判定「后台点击不生效」需要连续几批全没消（1 批可能是动画/卡顿）
            "_降级确认批次": 2,
            # 每次截图前把真实光标挪出棋盘：鼠标压在牌上时游戏会把那张牌
            # 换成淡青高亮，图案跟着偏色，识别最容易在这张牌上失手
            "_移开鼠标": True,
            # 挪开后等多久再截（毫秒）：高亮有淡出过渡，挪完立刻截会拍到残影
            "_移开鼠标等待(毫秒)": 150,
            # 一帧里有认不出的格子时，最多再截几帧取认得最全的那张（0 = 不重截）
            "_未知重读次数": 3,
            "_未知重读间隔(秒)": 0.15,
            # 未知格占到这么多就认为这帧没参考价值：不拿它排计划，等画面稳定
            "_未知容忍比例": 0.35,
            # 这一帧排不出对时，等游戏自己重排卡片、重新截图算几次。
            # 游戏在「盘上已经没有能配对的图」时会自动打乱卡片位置，
            # 所以「一开始算不出计划」不等于识别失效 —— 先等重排再算一次。
            # 只等有限轮：等满仍没重排，说明盘上其实有对、是我们认错了，
            # 交回原来的 no_pair / suspect / dead_end 判定，不会无限耗下去。
            # 6 轮是因为「重排落定」要连续两帧读到同一个新盘面才认，
            # 中间隔着重排动画，轮数少了会一直拍到卡片滑到一半的画面。
            "_无解重读次数": 6,
            "_无解重读间隔(秒)": 0.4,
            # 图案匹配阈值与「最佳/次佳」需要拉开的差距，低于此判为不认识
            "_识别阈值": 0.55,
            "_识别领先幅度": 0.04,
            "_同型模板合并阈值": 0.30,
            # 认不准时在格心周围再扫几像素（0 = 不扫）。
            # 卡面图案不严格居中，1~2px 偏差就能让分数从 0.78 掉到 0.50，
            # 于是那张牌整局都是 `?`（「剩两张一样的牌却有一张不点」）。
            "_识别扫描半径": 2,
            # 盘上只剩这么多张时改成「一对一对」重读再点：残局时游戏会把
            # 剩下的牌挪到一起（实测会挤成 2×2），一次性排好的坐标可能已经作废。
            "_末段重读张数": 8,
            # 只剩 2 张时直接连：牌是成对出现的，这两张必然同图案，
            # 哪怕有一张没认出来也不该把整局晾在这儿。0 = 关。
            "_末段直连": True,
            # 无解时点「重置」的上限，防止识别失效后无限重开。
            # 「重置」= 新开一局（整张牌面换新），不是刷新当前盘，用起来要有度。
            "_最大重置次数": 5,
            # 点重置前先存一张截图；点完再看几帧，确认新局真的起来了
            "_重置截图": True,
            # 「重置」后等新盘面出现的上限（秒）：新开一局有开局动画
            "_重开等待(秒)": 10.0,
            "_奇波时长上限(秒)": 300.0,
            # 是否允许沿棋盘最外一圈绕行（多数连连看允许，实测不通过就关掉）
            "_允许绕外圈": True,
            # 底板网格行列数（随关卡变化时改这里）
            "_棋盘列数": 10,
            "_棋盘行数": 8,
            # 「重置」按钮所在比例位置（1920x1080 实测 1577,530）
            "_重置按钮X": 0.821,
            "_重置按钮Y": 0.491,
            "画调试框": True,
        })
        self._kibo_detector = None
        self._kibo_board = None
        # 本局有没有「后台点击确实生效」的记录：用来判断投消息的通道能不能用
        self._kibo_click_ok = False
        # 本局是否用后台点击。None = 还没判定，按配置走。
        # 注意别写回 self.config：那会被框架存进 json，一局误判就永久变慢。
        self._kibo_bg_click = None
        # 连续几批全没消（用来确认后台点击真的不生效，而不是动画拖住了）
        self._kibo_bg_miss = 0
        # 开跑时被我们挪走的光标：((原屏幕坐标), (挪到的客户区坐标))
        self._kibo_parked = None
        # 本局自适应出来的消除确认时长；None = 用配置值。
        # 同样别写 config：一局「点太快」就把全局间隔调大，之后每局都慢。
        self._kibo_settle = None
        # 界面文字确认的节流缓存：(monotonic 时间戳, 结果)。
        # 几何判据每帧轮询，OCR 是模型推理（几十毫秒），不能每帧跑。
        self._kibo_ocr_cache = None
        self._kibo_confirm_ttl = 0.4
        # 「认得最全的那一帧」的原始画面：认不全停手时原样存档，
        # 否则只有一行日志，事后根本分不清是「图案没模板」还是「这帧被遮了」。
        self._kibo_last_frame = None

    # ── 懒加载与采样 ────────────────────────────────────────

    def _kibo(self) -> KiboPairDetector:
        if self._kibo_detector is None:
            self._kibo_detector = KiboPairDetector(
                threshold=float(self.config.get("_识别阈值", 0.55)),
                margin=float(self.config.get("_识别领先幅度", 0.04)),
                merge=float(self.config.get("_同型模板合并阈值", 0.30)),
                cols=int(self.config.get("_棋盘列数", 10)),
                rows=int(self.config.get("_棋盘行数", 8)),
                sweep=int(self.config.get("_识别扫描半径", 2)),
            )
            self.log_info(
                f"奇波好伙伴：载入 {len(self._kibo_detector.templates)} 种图案模板，"
                f"{len(self._kibo_detector.groups)} 类图案"
            )
        return self._kibo_detector

    def _kibo_pair_sample(self, frame):
        """卡帧判定用的采样：缩到 1/8，只看整体布局有没有变。"""
        return frame[::8, ::8, :3]

    # ── 界面文字确认 ────────────────────────────────────────

    def _kibo_text_confirm(self):
        """几何判据通过后，再看一眼界面文字，确认真的在连连看里。

        背景（2026-12-09 实测误判）：「编辑网格」界面的石台群是暖色大块，
        被 _find_panel 当成假底板 → is_active 误报 True → 进玩法读出 0 张
        → 「盘面已清空」→ 主循环 1~2 秒一轮地刷通知，根本停不下来。
        真界面上左上「奇波好伙伴」标题、右下「剩余奇波」标签 OCR 置信度
        1.0；误判界面两个区域都无识别结果（PP-OCRv6 离线实测）。

        结果节流 _kibo_confirm_ttl 秒：主循环每 0.1s 轮询几何判据，命中
        误判界面时不能每帧都烧一次 OCR。OCR 异常按「在局内」放行
        （fail-open）：引擎故障不该把功能整个弄死，代价只是退回旧行为，
        warning 日志可见。
        """
        now = time.monotonic()
        cached = self._kibo_ocr_cache
        if cached is not None and now - cached[0] < self._kibo_confirm_ttl:
            return cached[1]
        try:
            # find_boxes_by_name 对 str 是全等匹配，只有正则走 re.search；
            # 用子串正则才不怕识别文本带空格或异体字。两个锚点区域都含「奇波」。
            anchor = re.compile("奇波")
            hit = self.ocr(x=0.005, y=0.005, to_x=0.18, to_y=0.09, match=anchor) or \
                self.ocr(x=0.75, y=0.78, to_x=0.97, to_y=0.95, match=anchor)
            ok = bool(hit)
        except Exception as e:
            self.log_warning(f"奇波好伙伴：界面文字确认失败，按在局内处理（{e}）")
            ok = True
        self._kibo_ocr_cache = (now, ok)
        if not ok:
            self.log_debug(
                "奇波好伙伴：几何判据通过但界面文字没命中，忽略本帧"
                "（疑似编辑网格等其它界面）"
            )
        return ok

    # ── 主流程 ──────────────────────────────────────────────

    def _play_kibo_pair(self, hwnd):
        # 界面文字确认放最前：没命中就直接退出，误判界面连模板都不加载、
        # 状态栏不闪「正在消奇波」、也不进读盘循环。
        if not self._kibo_text_confirm():
            return
        detector = self._kibo()
        budget = float(self.config.get("_奇波时长上限(秒)", 300.0))
        max_resets = int(self.config.get("_最大重置次数", 5))
        padding = 1 if self.config.get("_允许绕外圈", True) else 0
        limit = int(self.config.get("_一次规划上限(对)", 0))

        blocked = set()     # 复核失败到达上限的「对」，后续跳过
        failed = {}         # 复核失败次数
        resets = 0
        stall = 0           # 连着几轮「计划跑完却一张没少」
        blurry = 0          # 连着几轮「认得太少，不敢点」
        started = self.active_time()
        # 每局重新试一次后台点击：上一局不通不代表这一局不通
        self._kibo_bg_click = None
        self._kibo_bg_miss = 0
        self._kibo_click_ok = False
        self._kibo_settle = None
        self._kibo_last_tries = 0      # 「只剩两张直接连」试了几次
        self.info_set("current task", self.tr("正在消奇波"))
        try:
            while self.active_time() - started < budget:
                if not self._can_input(hwnd):
                    return
                board = self._kibo_read(hwnd)
                if board is None:
                    # 连底板都看不到，多半已经退出玩法
                    self.log_info("奇波好伙伴：看不到盘面，结束")
                    break
                if board.count == 0:
                    self.log_info("奇波好伙伴：盘面已清空", notify=True)
                    break

                # 认得太少：多半是刚消完牌、整盘还在放消除动画/闪光，
                # 这时候硬点会用一张残缺的盘面乱点。等画面稳定再排。
                # 只剩 2 张时不看这个比例：1/2 = 50% 必然超线，
                # 而这两张按规则就是一对，交给下面的「末段直连」处理。
                tolerance = float(self.config.get("_未知容忍比例", 0.35))
                unknown = self._kibo_unknowns(board)
                if unknown > 0 and board.count > 2 and unknown / board.count > tolerance:
                    blurry += 1
                    if blurry >= 5:
                        self.log_info(
                            f"奇波好伙伴：连续 {blurry} 帧认不全（未知 {unknown}/{board.count} 张），"
                            f"停下等人工确认｜残留 {self._kibo_dump(board)}",
                            notify=True,
                        )
                        # 存下真正认不全的那一帧（原图 + 标注件）：
                        # 只看日志没法判断是「图案没模板」还是「画面被遮/糊了」。
                        self._kibo_shot("unknown", board, hwnd, frame=self._kibo_last_frame)
                        break
                    self.sleep(0.25)
                    continue
                blurry = 0

                # 只剩 2 张：不管认没认出来，这两张按规则就是一对，直接连
                if self._kibo_last_pair(hwnd, board):
                    self.sleep(max(0.0, float(self.config.get("_消除确认时长(秒)", 0.12))))
                    continue

                bounds = grid_bounds(board.cols, board.rows, padding)
                # 残局（牌少）时一对一对来：游戏会把剩下的牌挪到一起，
                # 一次排好几对的坐标很可能在点第二对时已经失效。
                planning = limit
                last_n = int(self.config.get("_末段重读张数", 8))
                if planning <= 0 and last_n > 0 and board.count <= last_n:
                    planning = 1
                plan, left = plan_all(board.cells, bounds, blocked, limit=planning)
                self._kibo_board = board

                if not plan:
                    # 游戏在「盘上已经没有能配对的图」时会自动重排卡片位置，
                    # 所以先等它重排、重新截图算一次，别一排不出对就当识别失效停手。
                    reread = self._kibo_wait_reshuffle(
                        hwnd, board, blocked, planning, padding,
                    )
                    if reread is not None:
                        # 卡片挪过位置了：blocked/failed 是按格子坐标记的，
                        # 旧格子上现在摆的是别的牌，全部作废
                        blocked.clear()
                        failed.clear()
                        board = reread
                        self._kibo_board = board
                        bounds = grid_bounds(board.cols, board.rows, padding)
                        plan, left = plan_all(board.cells, bounds, blocked, limit=planning)
                        if plan:
                            self.log_info(
                                f"奇波好伙伴：盘面被游戏重排，重新截图后排出 {len(plan)} 对"
                                f"（剩 {board.count} 张，排不完 {len(left)} 张）"
                            )

                if not plan:
                    # 排不出任何一对，分三种情形处理，别一律点重置
                    verdict = self._kibo_dead_verdict(board)
                    if verdict == "no_pair":
                        shot = self._kibo_shot("no_pair", board, hwnd)
                        self.log_info(
                            "奇波好伙伴：盘面上没有可配对的图案，疑似识别失效，先停下"
                            f"｜残留 {self._kibo_dump(board)}｜截图 {shot}",
                            notify=True,
                        )
                        break
                    if verdict == "suspect":
                        # 牌是成对出现的，某一类剩奇数张 → 一定是有张牌认错或没认出。
                        # 这时候点「重置」会把一张本来能解的盘面丢掉，所以先停手。
                        shot = self._kibo_shot("suspect", board, hwnd)
                        self.log_info(
                            f"奇波好伙伴：排不出对，可疑（{self._kibo_suspect_hint(board)}），"
                            f"多半是认错了牌，这次不重置"
                            f"｜截图 {shot}｜残留 {self._kibo_dump(board)}",
                            notify=True,
                        )
                        break
                    if resets >= max_resets:
                        shot = self._kibo_shot("dead_end", board, hwnd)
                        self.log_info(
                            f"奇波好伙伴：已重开 {resets} 次仍无解，停下等人工确认"
                            f"｜截图 {shot}｜残留 {self._kibo_dump(board)}",
                            notify=True,
                        )
                        break
                    self.info_set("current task", self.tr("无解，新开一局"))
                    fresh = self._kibo_reset(hwnd, board)
                    resets += 1
                    blocked.clear()
                    failed.clear()
                    stall = 0
                    if fresh is None:
                        self.log_info(
                            "奇波好伙伴：重置后没等到新盘面，停下等人工确认"
                            "（截图存在 logs/kibo_shots）",
                            notify=True,
                        )
                        break
                    continue

                self.info_set(
                    "current task",
                    self.tr(f"消奇波 剩 {board.count} 张（计划 {len(plan)} 对）"),
                )
                self.log_info(
                    f"奇波好伙伴：一次排出 {len(plan)} 对"
                    f"（剩 {board.count} 张，排不完 {len(left)} 张）"
                )

                after = self._kibo_run_plan(hwnd, board, plan, blocked, failed)
                if after is None:
                    break
                if after.count == 0:
                    self.log_info("奇波好伙伴：盘面已清空", notify=True)
                    break

                if after.count >= board.count:
                    stall += 1
                    self.log_info(
                        f"奇波好伙伴：这一轮没消掉牌（{board.count}→{after.count}），"
                        f"连续 {stall} 次"
                    )
                    if stall >= 2:
                        if resets >= max_resets:
                            shot = self._kibo_shot("stalled", after, hwnd)
                            self.log_info(
                                f"奇波好伙伴：重开 {resets} 次仍无进展，停下等人工确认"
                                f"｜截图 {shot}｜残留 {self._kibo_dump(after)}",
                                notify=True,
                            )
                            break
                        fresh = self._kibo_reset(hwnd, after)
                        resets += 1
                        blocked.clear()
                        failed.clear()
                        stall = 0
                        if fresh is None:
                            self.log_info(
                                "奇波好伙伴：重置后没等到新盘面，停下等人工确认"
                                "（截图存在 logs/kibo_shots）",
                                notify=True,
                            )
                            break
                else:
                    stall = 0
        finally:
            self._kibo_restore_cursor(hwnd)
            frame = self.executor.nullable_frame()
            if frame is not None and self._can_input(hwnd):
                self._stalled_frame = (hwnd, self._kibo_pair_sample(frame).copy())
            self._kibo_board = None
            self.info_set("current task", self.tr("奇波好伙伴已停止"))

    def _kibo_read(self, hwnd=None):
        """截一帧并识别，读到更全的就换掉；读不到返回 None。

        截图前一定先把光标挪出棋盘（见 `_kibo_park_cursor`）：
        鼠标压在哪张牌上，游戏就把那张牌换成淡青高亮、图案一起偏色，
        模板分数掉到认不出的地步，那张牌就永远进不了配对计划。

        一帧里还有认不出的格子就再截一帧、比一比，留认得最全的：
        消除动画期间整盘会被冲淡，实测能一帧 49 张全判成 `?`，
        只截一帧就会把「动画中」误当成「识别失效」然后停手。
        """
        attempts = 1 + max(0, int(self.config.get("_未知重读次数", 3)))
        gap = max(0.0, float(self.config.get("_未知重读间隔(秒)", 0.15)))
        detector = None
        best = None
        best_unknown = None
        for attempt in range(attempts):
            if attempt:
                self.sleep(gap)
            layout = best if best is not None else self._kibo_board
            self._kibo_park_cursor(hwnd, layout)
            frame = self.next_frame()
            if frame is None:
                break
            if detector is None:
                detector = self._kibo()
            board = detector.read(frame)
            if board is None:
                continue        # 这帧连底板都没找到，可能真是动画/退出了
            if board.count <= 0:
                return board    # 盘面空了，不用再试
            unknown = self._kibo_unknowns(board)
            if unknown == 0:
                self._kibo_last_frame = frame
                return board
            if best is None or unknown < best_unknown:
                best, best_unknown = board, unknown
                self._kibo_last_frame = frame
        return best

    @staticmethod
    def _kibo_unknowns(board):
        return sum(1 for label in board.cells.values() if label < 0)

    def _kibo_wait_reshuffle(self, hwnd, board, blocked, limit, padding):
        """这一帧排不出对时，等游戏自己重排卡片，再重新截图算一次。

        游戏在「盘上已经没有能配对的图」时会自动打乱卡片位置，所以
        「一开始算不出计划」不等于识别失效 —— 直接按识别失效停手，
        正好把游戏已经重排好的新盘面晾在那儿。这里等它重排、重新读一帧。

        **必须连续两帧读到同一个新盘面才算数**：重排有动画，只截一帧很可能
        拍到卡片滑到一半的画面，拿它去排计划会点错格子；更糟的是拿这种帧
        去做「识别失效」判定，会把本来能打完的局直接停掉。

        排不排得出计划交回调用方算 —— 重排之后必须先把按格子记的
        「复核失败对」清掉，否则旧的 blocked 会挡住新位置上的好对。

        Returns:
            重排落定的新盘面；一直没重排、或一帧都没读到则返回 None，
            调用方拿到 None 就走原来的 no_pair / suspect / dead_end 判定。
        """
        rounds = max(1, int(self.config.get("_无解重读次数", 6)))
        gap = max(0.0, float(self.config.get("_无解重读间隔(秒)", 0.4)))
        changed = None
        for _ in range(rounds):
            self.sleep(gap)
            fresh = self._kibo_read(hwnd)
            if fresh is None or fresh.count <= 0:
                # 这帧一张牌都没读到（动画/闪光），不能当结果，接着等
                continue
            if fresh.cells == board.cells:
                changed = None      # 又回到原盘面：重排还没开始，或刚才只是抖动
                continue
            if changed is not None and fresh.cells == changed.cells:
                return fresh        # 连续两帧一致 = 重排落定
            changed = fresh
        # 等满轮数：看到过变化但没等到确认帧 —— 认了，
        # 拿它总比拿已经过期的原盘面去判「识别失效」强。
        return changed

    def _kibo_last_pair(self, hwnd, board):
        """只剩 2 张时直接连：牌是成对出现的，这两张必然同图案。

        实测线上最后一局就卡在这里：盘上剩两张一模一样的牌、左右相邻，
        但左边那张因为卡面图案偏右 1~2px 只拿到 0.50 分 → 判成 `?` →
        排不出对 → 等重排（游戏不会重排，因为盘上「明明还有对」）→
        连续 5 帧认不全停手，一局白打。既然规则上这两张必然同型，
        只要位置上能连通就直接点，不用等认出图案。

        Returns:
            真点了返回 True；不是 2 张、连通不了、或开关关掉返回 False。
        """
        if board.count != 2 or not self.config.get("_末段直连", True):
            return False
        # 连不上就别死磕：最多试 3 次，仍剩 2 张就交回正常判定（会存档停手）
        if self._kibo_last_tries >= 3:
            return False
        cells = {cell: 0 for cell in board.cells}   # 两张强制同型再交给求解器
        padding = 1 if self.config.get("_允许绕外圈", True) else 0
        plan, _ = plan_all(cells, grid_bounds(board.cols, board.rows, padding), limit=1)
        if not plan:
            return False    # 中间被挡死，交回原来的判定流程
        first, second, turns = plan[0]
        if not self._can_input(hwnd):
            return True
        self.info_set("current task", self.tr("消奇波 最后两张"))
        self.log_info(f"奇波好伙伴：只剩 2 张，直接连 {first}↔{second}·{turns}折")
        self._kibo_last_tries += 1
        self._kibo_click(hwnd, board, first)
        low = max(0.0, float(self.config.get("_两击间隔下限(毫秒)", 250)) / 1000)
        high = max(low, float(self.config.get("_两击间隔上限(毫秒)", 600)) / 1000)
        self.sleep(random.uniform(low, high))
        self._kibo_click(hwnd, board, second)
        return True

    def _kibo_run_plan(self, hwnd, board, plan, blocked, failed):
        """按计划连续点完一批。

        每 `_校验间隔(对)` 对复核一次：把这一批里点过的格子拿到新画面上对一遍，
        有一张还在就说明这对没消（认错图案 / 点了没生效），立刻停手并交给上层重排。
        全部跑完再复核最后一帧，返回最新盘面。
        """
        low = max(0.0, float(self.config.get("_两击间隔下限(毫秒)", 250)) / 1000)
        high = max(low, float(self.config.get("_两击间隔上限(毫秒)", 600)) / 1000)
        gap_low = max(0.0, float(self.config.get("_对间停顿下限(毫秒)", 180)) / 1000)
        gap_high = max(gap_low, float(self.config.get("_对间停顿上限(毫秒)", 450)) / 1000)
        if self._kibo_settle is None:
            self._kibo_settle = max(0.02, float(self.config.get("_消除确认时长(秒)", 0.12)))
        settle = self._kibo_settle
        every = int(self.config.get("_校验间隔(对)", 5))
        if every <= 0:
            # 0 = 只在计划跑完时复核一次，真正的一口气点完
            every = max(1, len(plan))

        self._kibo_draw(board, full=True)
        batch = []
        for index, (first, second, turns) in enumerate(plan, 1):
            if not self._can_input(hwnd):
                return None
            self._kibo_draw(board, (first, second, turns))
            self._kibo_click(hwnd, board, first)
            self.sleep(random.uniform(low, high))
            self._kibo_click(hwnd, board, second)
            self.sleep(settle)
            # 每对之间再随机歇一下：两段延时合起来约 0.6~1.1 秒一对，
            # 既留出消除动画的时间，也不会像机器一样匀速往下砸。
            if index < len(plan):
                self.sleep(random.uniform(gap_low, gap_high))
            batch.append((first, second, turns))

            last = index == len(plan)
            if len(batch) < every and not last:
                continue
            after = self._kibo_read(hwnd)
            if after is None:
                return None
            stale = [pair for pair in batch if pair[0] in after.cells or pair[1] in after.cells]
            self._kibo_log_batch(batch, stale, after)
            if stale and len(stale) == len(batch) and not self._kibo_click_ok:
                # 连续几批全都没消、而且一次都没成功过：才认定后台点击真的不通。
                # 只失败一批不够——动画拖住、窗口刚失去焦点都会造成同样现象，
                # 而一旦误判就去点真实鼠标，之后每对要多花两秒。
                self._kibo_bg_miss += 1
                if (self._kibo_bg_click is not False
                        and self._kibo_bg_miss >= int(self.config.get("_降级确认批次", 2))):
                    self._kibo_bg_click = False
                    self.log_info("奇波好伙伴：后台点击连续没反应，本局改用真实鼠标")
            else:
                self._kibo_bg_miss = 0
            if stale:
                for first, second, _ in stale:
                    key = (first, second)
                    failed[key] = failed.get(key, 0) + 1
                    if failed[key] >= PAIR_RETRY_LIMIT:
                        blocked.add(key)
                # 只错了一部分多半是动画还没放完就点下一对：把间隔调大一点再试
                tighter = min(0.5, round(settle * 1.5, 3))
                if len(stale) < len(batch) and tighter > settle:
                    self._kibo_settle = tighter
                    self.log_info(f"奇波好伙伴：点太快了，消除确认时长调到 {tighter:.2f}s")
                return after
            self._kibo_click_ok = True
            batch.clear()
            board = after
            self._kibo_board = after
        return board

    # ── 动作 ────────────────────────────────────────────────

    def _kibo_click(self, hwnd, board, cell):
        """点牌中心附近（±10% 内随机），避免每次同一像素。"""
        box = board.boxes.get(cell)
        if box is None:
            return False
        width, height = board.size
        if width <= 0 or height <= 0:
            return False
        x, y, w, h = box
        center_x = x + w / 2 + random.uniform(-0.1, 0.1) * w
        center_y = y + h / 2 + random.uniform(-0.1, 0.1) * h
        if not self._can_input(hwnd):
            return False
        return self._kibo_click_xy(
            hwnd,
            round(self.width * center_x / width),
            round(self.height * center_y / height),
        )

    def _kibo_click_xy(self, hwnd, x, y):
        """点一下客户区坐标 (x, y)。

        两条通道：
        - 后台点击（`_后台点击=True`）：往窗口投 WM_LBUTTONDOWN/UP，不碰系统光标。
          实测这游戏不认，所以默认关着。
        - 原生鼠标（默认）：SetCursorPos + mouse_event，单次约 30ms。
          框架的 `click_at` 走 `run_at_window_pos`：移动 → 睡 0.5s → 点 →
          再睡 0.5s → 还原光标，单次 1.1s，26 对光这一项就要 60 秒。
        """
        backend = self._kibo_bg_click
        if backend is None:
            backend = bool(self.config.get("_后台点击", False))
        if backend:
            interaction = getattr(getattr(self, "executor", None), "interaction", None)
            post = getattr(interaction, "post", None)
            if post is not None:
                try:
                    import time as _time

                    import win32api
                    import win32con

                    try:
                        interaction.try_activate()
                    except Exception:
                        pass
                    down_time = max(1, int(self.config.get("_点击按下时长(毫秒)", 8))) / 1000
                    pos = win32api.MAKELONG(int(x), int(y))
                    post(win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, pos)
                    _time.sleep(down_time)
                    post(win32con.WM_LBUTTONUP, 0, pos)
                    return True
                except Exception as exc:
                    self.log_info(f"奇波好伙伴：后台点击不可用（{exc}），改用真实鼠标")
        self._kibo_fast_click(hwnd, x, y)
        return True

    def _kibo_focus(self, hwnd):
        """确保游戏在前台。

        真实鼠标点击是系统级注入，点的是屏幕坐标——游戏在后台时这一下会
        落到别的窗口上，既点不动牌，还可能误操作别的程序。
        """
        handle = getattr(hwnd, "handle", hwnd)
        try:
            import win32gui

            if handle and win32gui.GetForegroundWindow() == int(handle):
                return True
        except Exception:
            pass
        window = getattr(
            getattr(getattr(self, "executor", None), "device_manager", None),
            "hwnd_window",
            None,
        )
        try:
            if window is None:
                return False
            window.bring_to_front()
            self.sleep(0.05)
            return bool(window.is_foreground())
        except Exception as exc:
            self.log_info(f"奇波好伙伴：切前台失败（{exc}），本轮改用框架点击")
            return False

    def _kibo_fast_click(self, hwnd, x, y):
        """原生鼠标点击：移过去 → 按下 → 抬起，约 30ms。

        比框架 click_at 省掉两次 0.5 秒的固定等待。把光标挪到目标上是有代价的
        （会触发那张牌的悬停高亮），但只在点击的瞬间，之后截图前会挪开。
        """
        handle = getattr(hwnd, "handle", hwnd) if hwnd is not None else None
        if not self._kibo_focus(hwnd):
            # 切不到前台就别盲点：退回框架路径，它自己会激活窗口
            self.click_at(x, y)
            return
        try:
            import time as _time

            import win32api
            import win32con
            import win32gui

            if handle is not None:
                screen_x, screen_y = win32gui.ClientToScreen(handle, (int(x), int(y)))
            else:
                screen_x, screen_y = int(x), int(y)
            win32api.SetCursorPos((int(screen_x), int(screen_y)))
            move_wait = max(0, int(self.config.get("_鼠标移动等待(毫秒)", 25))) / 1000
            if move_wait > 0:
                _time.sleep(move_wait)
            down_time = max(1, int(self.config.get("_点击按下时长(毫秒)", 8))) / 1000
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
            _time.sleep(down_time)
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        except Exception as exc:
            # 原生注入失败（权限/桌面会话异常）就退回框架路径，慢但能点
            self.log_info(f"奇波好伙伴：原生鼠标点击不可用（{exc}），退回框架点击")
            self.click_at(x, y)

    @staticmethod
    def _kibo_board_rect(board, width, height):
        """棋盘在客户区里的范围 (left, top, right, bottom)，像素。

        有底板就用底板的真实外框（读数来自上一帧，比例稳定），
        没有就退回经验比例，宁可多框一点也别漏掉正在悬停的那张牌。
        """
        if board is not None and board.panel is not None and board.size[0] > 0:
            px, py, pw, ph = board.panel
            fw, fh = board.size
            # 卡牌有投影，牌面比底板略大，四周再各放宽 1.5%
            pad_x = 0.015 * width
            pad_y = 0.015 * height
            return (
                px / fw * width - pad_x,
                py / fh * height - pad_y,
                (px + pw) / fw * width + pad_x,
                (py + ph) / fh * height + pad_y,
            )
        return (0.24 * width, 0.10 * height, 0.76 * width, 0.90 * height)

    @staticmethod
    def _kibo_offboard_xy(rect, width, height):
        """挑一个棋盘外的落点：优先左右空白带，两边都挤就退回左上角。

        走侧边而不是四个角，是因为棋盘左右基本都是空背景，
        不容易误踩到别的按钮上；取竖直中线是为了离最上/最下的牌都远。
        """
        left, top, right, bottom = rect
        mid_y = (top + bottom) / 2
        margin = max(10.0, 0.02 * width)
        if left - margin >= 8:
            return left - margin, mid_y
        if right + margin <= width - 8:
            return right + margin, mid_y
        return max(4.0, 0.02 * width), max(4.0, 0.03 * height)

    def _kibo_park_cursor(self, hwnd, board=None):
        """把真实光标挪到棋盘外，再截图。

        这不是为了「点得准」，而是为了「看得准」：鼠标停在哪张牌上，
        游戏就把那张牌的底色换成淡青高亮、图案一起偏色，识别最容易在
        这张牌上失手——看起来就像「中间那张永远不点」。
        只在光标确实压在棋盘内时才动它，已经在外面就一分钱不花；
        挪完要等高亮淡出，立刻截会拍到残影。
        """
        if not self.config.get("_移开鼠标", True) or hwnd is None:
            return
        width, height = self.width, self.height
        if width <= 0 or height <= 0:
            return
        try:
            import ctypes

            import win32gui
            from ctypes import wintypes

            handle = getattr(hwnd, "handle", hwnd)
            point = wintypes.POINT()
            ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
            client_x, client_y = win32gui.ScreenToClient(handle, (point.x, point.y))

            rect = self._kibo_board_rect(board, width, height)
            left, top, right, bottom = rect
            if not (left <= client_x <= right and top <= client_y <= bottom):
                return  # 光标不在棋盘上，不用打扰
            if self._kibo_parked is None:
                self._kibo_parked = ((point.x, point.y), None)

            target_x, target_y = self._kibo_offboard_xy(rect, width, height)
            screen_x, screen_y = win32gui.ClientToScreen(
                handle, (int(target_x), int(target_y))
            )
            ctypes.windll.user32.SetCursorPos(int(screen_x), int(screen_y))
            self._kibo_parked = (self._kibo_parked[0], (int(target_x), int(target_y)))

            wait = max(0, int(self.config.get("_移开鼠标等待(毫秒)", 150))) / 1000
            if wait > 0:
                self.sleep(wait)
        except Exception as exc:
            self.log_info(f"奇波好伙伴：光标没能移开（{exc}），继续跑")

    def _kibo_restore_cursor(self, hwnd):
        """收尾把开跑前挪走的光标还回去；用户中途自己动过就不打扰。"""
        spot, parked_at = self._kibo_parked or (None, None)
        self._kibo_parked = None
        if spot is None or parked_at is None or hwnd is None:
            return
        try:
            import ctypes

            import win32gui
            from ctypes import wintypes

            handle = getattr(hwnd, "handle", hwnd)
            point = wintypes.POINT()
            ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
            now_x, now_y = win32gui.ScreenToClient(handle, (point.x, point.y))
            if abs(now_x - parked_at[0]) > 8 or abs(now_y - parked_at[1]) > 8:
                return  # 光标已经不在我们放的位置，说明用户自己挪过
            ctypes.windll.user32.SetCursorPos(int(spot[0]), int(spot[1]))
        except Exception:
            pass

    def _kibo_reset(self, hwnd, board=None):
        """点右侧「重置」新开一局，并把前后画面存下来。

        「重置」不是刷新当前盘，而是**整张牌面换新的**：已经消掉的进度、已经
        排好的计划全部作废。所以只当真正的死局才用，用完必须重新读盘重新排；
        读不到新盘面就返回 None，由上层停手——绝不拿旧盘面接着点。

        点之前先存一张截图（默认存 logs/kibo_shots）：万一这次重置是误判，
        事后还能看出当时盘面长什么样。
        """
        if self.config.get("_重置截图", True):
            self._kibo_shot("reset_before", board, hwnd)
        if not self._can_input(hwnd):
            return None
        center_x = float(self.config.get("_重置按钮X", 0.821))
        center_y = float(self.config.get("_重置按钮Y", 0.491))
        self.log_info("奇波好伙伴：无解，点「重置」新开一局（不是刷新，牌面会整张换掉）")
        self._kibo_click_xy(hwnd, round(self.width * center_x), round(self.height * center_y))
        self.sleep(0.8)
        if self.config.get("_重置截图", True):
            # 点完立刻留一张：能看出「重置」按钮到底打开了什么界面
            self._kibo_shot("reset_after", None, hwnd)

        # 新开一局有开局动画，盘面要过几秒才出来，所以轮询到认得全的盘为止
        deadline = self.active_time() + max(1.0, float(self.config.get("_重开等待(秒)", 10.0)))
        tolerance = float(self.config.get("_未知容忍比例", 0.35))
        while self.active_time() < deadline:
            if not self._can_input(hwnd):
                return None
            fresh = self._kibo_read(hwnd)
            if fresh is not None and fresh.count > 0:
                unknown = self._kibo_unknowns(fresh)
                if unknown == 0 or unknown / fresh.count <= tolerance:
                    self.log_info(f"奇波好伙伴：新局已开，{fresh.count} 张，重新排")
                    return fresh
            self.sleep(0.3)
        self._kibo_shot("reset_timeout", None, hwnd)
        return None

    # ── 日志与调试 ──────────────────────────────────────────

    def _kibo_shot_dir(self):
        """截图存档目录，默认 <working>/logs/kibo_shots。

        不用框架的 screenshots/：那边超过 300MB 或超过 7 天会被自动清掉，
        而这些图是留着给人排查的，清掉就白拍了。
        """
        folder = str(self.config.get("_调试截图目录", "") or "").strip()
        if not folder:
            # src/tasks/trigger/auto_kibo_pair_task.py → 上三级就是 working/
            folder = str(Path(__file__).resolve().parents[3] / "logs" / "kibo_shots")
        path = Path(folder)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _kibo_shot(self, tag, board=None, hwnd=None, frame=None):
        """存一张 png 到存档目录，返回路径（存不下来返回 None）。

        有盘面时同时存一张标注件：每格画框，认出来的写类别号，认不出的标红
        写 `?`——事后只看原图分不清是「认错了」还是「漏认了」，标注件能。
        """
        try:
            import cv2
            import numpy as np
        except Exception as exc:
            self.log_info(f"奇波好伙伴：截图存档不可用（{exc}）")
            return None
        try:
            if frame is None:
                self._kibo_park_cursor(hwnd, board)
                frame = self.next_frame()
            if frame is None:
                return None
            image = np.asarray(frame)[:, :, :3].copy()
            folder = self._kibo_shot_dir()
            name = f"{time.strftime('%Y%m%d-%H%M%S')}_{tag}"
            raw_path = folder / f"{name}.png"
            self._kibo_write_png(cv2, raw_path, image)
            if board is None or board.size[0] <= 0:
                return str(raw_path)
            marked = image.copy()
            # 盘面坐标在识别器的参考帧里（见 kibo_pair_detector.REFERENCE_WIDTH），
            # 存档的却是采集原分辨率的原图，画框前得按比例缩回去 ——
            # 否则 4K 截图上整框会缩在左上角一小块，标注件直接作废。
            fw, fh = board.size
            if fw <= 0 or fh <= 0:
                return str(raw_path)
            scale_x = image.shape[1] / fw
            scale_y = image.shape[0] / fh
            for cell, box in board.boxes.items():
                x, y, w, h = box
                x, y, w, h = x * scale_x, y * scale_y, w * scale_x, h * scale_y
                label = board.cells.get(cell, -1)
                # 认不出的格标红写 ?、认出来的标绿写类别号
                color = (0, 0, 255) if label < 0 else (0, 150, 0)
                text = f"{cell[0]},{cell[1]}:{'?' if label < 0 else label}"
                cv2.rectangle(marked, (int(x), int(y)), (int(x + w), int(y + h)), color, 2)
                # 文字压在牌的左上角内侧、垫一块实心底色：牌面是浅木色，
                # 直接画细字在上面根本看不清（截图缩小后更糊）。
                scale, thick = 0.55, 1
                (tw, th), base = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, thick)
                x1, y1 = int(x), int(y)
                cv2.rectangle(marked, (x1, y1), (x1 + tw + 5, y1 + th + base + 3), color, -1)
                cv2.putText(
                    marked, text, (x1 + 2, y1 + th + 2),
                    cv2.FONT_HERSHEY_SIMPLEX, scale, (255, 255, 255), thick, cv2.LINE_AA,
                )
            marked_path = folder / f"{name}_marked.png"
            self._kibo_write_png(cv2, marked_path, marked)
            return str(marked_path)
        except Exception as exc:
            self.log_info(f"奇波好伙伴：截图没存下来（{exc}）")
            return None

    @staticmethod
    def _kibo_write_png(cv2, path, image):
        """用 imencode+tofile 写盘：cv2.imwrite 遇到中文路径会直接失败。"""
        ok, buffer = cv2.imencode(".png", image)
        if not ok:
            raise IOError(f"编码失败：{path}")
        buffer.tofile(str(path))

    @staticmethod
    def _kibo_dead_verdict(board):
        """排不出对时判断该不该点「重置」。

        - "no_pair"：连两张同图案的都没有 → 识别已经失效，停手。
        - "suspect"：还有认不出的牌，或某类图案剩奇数张 → 牌是成对的，数目对不上
          只可能是认错了/漏认了一张，此时「无解」是假的，重置会把能解的盘面扔掉。
        - "dead_end"：数目都对得上，就是真的走不通 → 才值得新开一局。
        """
        if pairable_types(board.cells) == 0:
            return "no_pair"
        if (KiboPairGameplayMixin._kibo_unknowns(board)
                or KiboPairGameplayMixin._kibo_odd_types(board)):
            return "suspect"
        return "dead_end"

    @staticmethod
    def _kibo_suspect_hint(board):
        """写清「为什么说这帧认错了」：漏认几张、哪类剩奇数张。"""
        parts = []
        unknown = KiboPairGameplayMixin._kibo_unknowns(board)
        if unknown:
            parts.append(f"有 {unknown} 张没认出来")
        odd = KiboPairGameplayMixin._kibo_odd_types(board)
        if odd:
            parts.append(odd)
        return "、".join(parts) or "数目对不上"

    @staticmethod
    def _kibo_odd_types(board):
        """某几种图案剩奇数张就写出来，否则返回空串。

        牌一定是成对出现的，剩奇数张只可能是「有张牌认错了、或没认出来」。
        这时候的「无解」是假的，点重置等于把一张能解的盘面直接扔掉。
        """
        odd = [f"图案{label}剩{count}张" for label, count in sorted(type_counts(board.cells).items())
               if count % 2]
        return "、".join(odd)

    def _kibo_log_batch(self, batch, stale, after):
        """一批点完写一行，日志量从「每对一行」降到「每 5 对一行」。"""
        detail = " ".join(
            f"({a[0]},{a[1]})↔({b[0]},{b[1]})·{t}折" for a, b, t in batch
        )
        if stale:
            miss = " ".join(f"({a[0]},{a[1]})↔({b[0]},{b[1]})" for a, b, _ in stale)
            self.log_info(
                f"奇波好伙伴：复核发现 {len(stale)} 对没消（{miss}）"
                f"｜这批 {detail}｜剩 {after.count} 张"
            )
            return
        self.log_info(
            f"奇波好伙伴：消掉 {len(batch)} 对，剩 {after.count} 张｜{detail}"
        )

    @staticmethod
    def _kibo_dump(board):
        """把残留盘面写进日志，方便事后判断是「真无解」还是「识别错了」。

        未知格单独计数，不再逐个印 `?`：一帧 49 张全认不出时，原来会打一整行
        没人看得懂的坐标，看不出「这帧根本不能用」。
        但只剩个位数时必须把坐标和分数写出来 —— 有了坐标才能跟原图对位，
        有了分数才能分辨「差一点过阈值（0.5x）」还是「完全不是一回事（0.1x）」。
        """
        items = sorted(board.cells.items(), key=lambda kv: (kv[0][1], kv[0][0]))
        known = [f"{cell}{label}" for cell, label in items if label >= 0]
        unknown = [
            f"{cell}?{board.scores.get(cell, 0.0):.2f}"
            for cell, label in items if label < 0
        ]
        head = f"{board.count} 张"
        if unknown:
            head += f"（其中 {len(unknown)} 张不认识 {' '.join(unknown)}）"
        return f"{head}：{' '.join(known)}" if known else f"{head}：一张都没认出来"

    def _kibo_draw(self, board, move=None, full=False):
        if not self.config.get("画调试框", True):
            return
        width, height = board.size
        if width <= 0 or height <= 0:
            return

        def to_box(cell):
            x, y, w, h = board.boxes[cell]
            return self.box_of_screen(x / width, y / height, (x + w) / width, (y + h) / height)

        if full:
            cells = [cell for cell in board.cells if cell in board.boxes]
            self.draw_boxes("kibo_cells", [to_box(cell) for cell in cells])
        if move:
            self.draw_boxes(
                "kibo_pair",
                [to_box(move[0]), to_box(move[1])],
                color="green",
            )
