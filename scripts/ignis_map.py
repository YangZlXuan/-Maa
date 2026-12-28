"""伊格尼斯 540×960 地图。总览白框表示视野，右上角坐标只表示人物。"""

import logging
from math import dist

import cv2
import numpy as np
from maa.define import Rect

from check_mumu import capture, recognize, task_time as monotonic
from claim_rewards import button, check_stop, fight_slime, on_map, slime_target, tap, wait_for_map
from project_paths import RESOURCE
from weekly_mines import CHANNELS, in_channel


# 最小缩放的实机总览，每格 8 像素。以游戏格子中心换算，Y 向北递增。
ORIGIN_X, ORIGIN_Y, CELL = 24, 1814, 8
X_MIN, X_MAX = 10, 333
Y_MIN, Y_MAX = 10, 188
logger = logging.getLogger("assistant.food")


# 由 306 个不同的采集坐标合并出的 84 个视野中心，单位为游戏格，保留半格精度。
# 已按搜索顺序排列，不能把相邻的中心当作原始采集点再次合并。
DEFAULT_FOOD_CENTERS = (
    (255, 173), (261.5, 167.5), (259, 155), (263.5, 153.5), (265, 144),
    (272.5, 136.5), (254, 136), (247.5, 134), (249, 128.5), (243.5, 117),
    (244, 114), (230.5, 110), (233.5, 100.5), (233, 74.5), (222.5, 72),
    (206, 65), (213, 53), (229.5, 49.5), (238, 51), (244.5, 61.5),
    (242, 35.5), (230.5, 29.5), (221, 38), (189, 47.5), (192, 55),
    (185.5, 72), (191.5, 82), (198, 83), (190, 105.5), (202.5, 114.5),
    (215.5, 132.5), (222, 127), (225.5, 133), (231, 155), (248.5, 154),
    (260.5, 113), (259.5, 109.5), (299, 124), (300, 130.5), (295.5, 144),
    (299.5, 153.5), (310.5, 120.5), (314.5, 117.5), (310.5, 105), (307.5, 76.5),
    (308, 64), (320.5, 54), (297, 45.5), (285.5, 59.5), (278, 33),
    (265.5, 33.5), (261, 26), (258.5, 26), (295, 19.5), (172.5, 63),
    (159, 69.5), (136, 50.5), (125.5, 47.5), (113.5, 51.5), (88.5, 22.5),
    (75.5, 29), (53, 32), (55, 50.5), (67, 59.5), (70, 59),
    (39, 75), (21, 68), (16.5, 51.5), (52, 96.5), (54, 111),
    (61, 117.5), (73, 115), (106, 133), (116, 137), (149, 122),
    (162.5, 116), (164, 125), (169.5, 136.5), (182.5, 134.5), (188, 137.5),
    (194.5, 146), (179.5, 127), (160.5, 103.5), (173.5, 161.5),
)
FOOD_VIEW_SPAN = 3


def blocking_notice(tasker, frame):
    # 游戏重连时只有屏幕中央被遮住，四角的地图按钮仍能匹配。
    if recognize(tasker, frame, "food_reconnecting", (190, 444, 160, 72)).hit:
        return "正在重连"
    # 只认左侧邀请条上成对的“拒绝 / 同意”，不使用头像、昵称或副本名。
    if recognize(tasker, frame, "food_team_invite", (0, 420, 340, 360), threshold=0.88).hit:
        return "组队邀请"
    return ""


def wait_for_clear(tasker, frame, stop, *, positioning=False):
    """只观察遮挡是否消失，返回新画面和暂停时长。定位失效时沿用跳过视野的流程。"""
    notice = blocking_notice(tasker, frame)
    if not notice:
        return frame, 0
    logger.info("食材采集遇到「%s」，暂停操作。", notice)
    start = monotonic()
    reconnect_start = None
    while True:
        if notice == "正在重连" and reconnect_start is None:
            reconnect_start = monotonic()
        if not notice:
            if not positioning or reconnect_start is None:
                break
            # 重连后可能先黑屏再回到角色身边。只有总览可重新对齐，不能沿用断线前的滑动位置。
            if on_map(tasker, frame):
                logger.info("游戏重连后回到地图，跳过未确认的视野，下一处重新定位。")
                frame = None
                break
            if overview(tasker, frame):
                break
        if reconnect_start is not None and monotonic() - reconnect_start >= 60:
            raise SystemExit("游戏重连后 60 秒内未恢复可用画面，已停止食材采集。")
        check_stop(stop, 0.5)
        frame = capture(tasker.controller)
        notice = blocking_notice(tasker, frame)
    return frame, monotonic() - start


def map_frame(tasker, stop, *, positioning=False):
    frame, _ = wait_for_clear(tasker, capture(tasker.controller), stop, positioning=positioning)
    return frame


def atlas_image():
    atlas = cv2.imdecode(np.fromfile(RESOURCE / "ignis.png", np.uint8), cv2.IMREAD_COLOR)
    if atlas is None:
        raise SystemExit("无法读取伊格尼斯总览图。")
    return atlas


def scan_route(atlas):
    # 三种地形的浅色区域可以通行。把被地名遮住的小间隙连起来，保留边缘一格。
    xs = ORIGIN_X + CELL * np.arange(X_MIN, X_MAX + 1)
    ys = ORIGIN_Y - CELL * np.arange(Y_MAX, Y_MIN - 1, -1)
    land = atlas[ys[:, None], xs].astype(int)
    mask = np.zeros(land.shape[:2], np.uint8)
    for color in ((227, 199, 178), (105, 90, 144), (166, 146, 142)):
        mask[np.max(np.abs(land - color), axis=2) <= 12] = 1
    kernel = np.ones((3, 3), np.uint8)
    mask = cv2.dilate(cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel), kernel)
    # 每屏约 7×12.5 格，步进 4×5 格避开右上小地图及底部消息栏。
    route = []
    for row in range(0, len(ys), 5):
        strip = mask[row:row + 5].any(axis=0)
        line = [(int(xs[col]) + 12, int(ys[row]) + 20)
                for col in range(0, len(xs), 4) if strip[col:col + 4].any()]
        route.extend(reversed(line) if row // 5 % 2 else line)
    return route


def optimized_route(points):
    # 只合并默认视野之外的本地记录，避免重复搜索或移动已经确认的中心。
    groups = []
    for x, y in sorted(points, key=lambda p: (-p[1], p[0])):
        if any(max(abs(x - cx), abs(y - cy)) <= FOOD_VIEW_SPAN / 2 for cx, cy in DEFAULT_FOOD_CENTERS):
            continue
        # 从北到南合并，限制整组跨度，避免一串相邻点连成超出单屏的长条。
        for i, (left, right, top, _) in enumerate(groups):
            left, right = min(x, left), max(x, right)
            if right - left <= FOOD_VIEW_SPAN and top - y <= FOOD_VIEW_SPAN:
                groups[i] = left, right, top, y
                break
        else:
            groups.append((x, x, y, y))

    # 从默认起点出发，按距离就近插入新增视野，最后转换为底图像素坐标。
    centers = list(DEFAULT_FOOD_CENTERS)
    centers.extend(((left + right) / 2, (top + bottom) / 2) for left, right, top, bottom in groups)
    route = []
    while centers:
        point = min(centers, key=lambda p: dist(route[-1], p)) if route else centers[0]
        route.append(point)
        centers.remove(point)
    return [(ORIGIN_X + int(x * CELL), ORIGIN_Y - int(y * CELL)) for x, y in route]


def overview(tasker, frame):
    return (recognize(tasker, frame, "ignis_title", (0, 5, 170, 68), threshold=0.88).hit
            or (recognize(tasker, frame, "ignis_selected", (428, 866, 103, 94)).hit
                and recognize(tasker, frame, "ignis_legend", (390, 20, 145, 56)).hit))


def close_overview(tasker, stop, *, positioning=False):
    # 角色头像定位按钮会盖住左下角，即使点箭头边缘也可能跳回人物。
    # 只在已确认的伊格尼斯总览里使用 Android 返回键。
    check_stop(stop)
    if not tasker.controller.post_click_key(4).wait().succeeded:
        raise ConnectionError("关闭伊格尼斯总览失败。")
    # 返回动画或消息可能挡住地图。只按一次返回，后续只截图，不重复操作。
    deadline = monotonic() + 5
    check_stop(stop, 0.5)
    while (now := monotonic()) < deadline:
        frame, paused = wait_for_clear(tasker, capture(tasker.controller), stop, positioning=positioning)
        if frame is None:
            return None
        deadline += paused
        if on_map(tasker, frame) and monotonic() <= deadline:
            return frame
        next_check = min(now + 0.3, deadline)
        check_stop(stop, max(0, next_check - monotonic()))
    raise SystemExit("关闭伊格尼斯总览后 5 秒内未确认返回采集地图，停止定位。")


def dismiss_teleport(tasker, frame, stop):
    # 建筑详情会遮住地图。只识别黄色“传送”按钮，不点击按钮本身或通用确认框。
    if not recognize(tasker, frame, "ignis_teleport", (105, 460, 330, 350), threshold=0.90).hit:
        return None
    check_stop(stop, 0.45)  # 等卡片入场，动画中点空白会被游戏忽略。
    tap(tasker, Rect(240, 808, 60, 24), stop, delay=0.65)
    frame = map_frame(tasker, stop)
    if not (overview(tasker, frame) or on_map(tasker, frame)):
        raise SystemExit("已点击传送面板外的空白处，未确认返回地图。")
    return frame


def enter(tasker, stop, report):
    frame = map_frame(tasker, stop)
    if any(in_channel(tasker, frame, c) for c in CHANNELS):
        tap(tasker, button(tasker, frame, "chat_close", (0, 885, 62, 71)), stop)
        frame = map_frame(tasker, stop)
    dismissed = dismiss_teleport(tasker, frame, stop)
    if dismissed is not None:
        frame = dismissed
    if overview(tasker, frame):
        return close_overview(tasker, stop)
    if on_map(tasker, frame):
        slime = slime_target(tasker, frame)
        if slime:
            fight_slime(tasker, slime, stop, report, wait_for_clear=wait_for_clear)
        tap(tasker, Rect(68, 925, 10, 10), stop)
        frame = wait_for_map(tasker, stop, report, entering=False)
        frame, _ = wait_for_clear(tasker, frame, stop)
    if recognize(tasker, frame, "home").hit:
        # 只匹配传送门中部。右上角的红色提醒因角色而异，不应包含在模板内。
        entry = recognize(tasker, frame, "ignis_world", (428, 878, 110, 82)).box
        if entry is None:
            raise SystemExit("未识别到家园右下角的「世界」入口，请检查是否有遮挡。")
        tap(tasker, entry, stop)
        frame = map_frame(tasker, stop)
    if not recognize(tasker, frame, "ignis_world_open", (428, 878, 110, 82)).hit:
        raise SystemExit("未识别到世界界面。请退出任务页、活动页或弹窗，回到家园、世界或地图后再开始食材采集。")
    planet = button(tasker, frame, "ignis_planet", (60, 100, 434, 746))
    tap(tasker, planet, stop, delay=1.5)
    for _ in range(32):
        check_stop(stop, 0.25)
        frame = map_frame(tasker, stop)
        if on_map(tasker, frame):
            return frame
    raise SystemExit("未确认进入伊格尼斯，已停止食材采集。")


class ViewNotAligned(SystemExit):
    """总览画面与底图无法对齐。"""


def camera(atlas, frame, small=False):
    # 去除四周按钮，先缩小搜索整图，再在原图上精确对齐，避免逐次累积拖动误差。
    patch = frame[198:762, 48:492]
    if not small:
        patch = cv2.resize(patch, (296, 376), interpolation=cv2.INTER_AREA)
    h, w = patch.shape[:2]
    coarse = cv2.resize(atlas, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    sample = cv2.resize(patch, (w // 4, h // 4), interpolation=cv2.INTER_AREA)
    _, _, (x, y), _ = cv2.minMaxLoc(cv2.matchTemplate(coarse, sample, cv2.TM_SQDIFF_NORMED))
    x, y = max(x * 4 - 9, 0), max(y * 4 - 9, 0)
    area = atlas[y:y + h + 18, x:x + w + 18]
    score, _, (i, j), _ = cv2.minMaxLoc(cv2.matchTemplate(area, patch, cv2.TM_SQDIFF_NORMED))
    contrast = patch.std()
    if score > 0.08 or contrast < 10:
        raise ViewNotAligned(f"无法将当前视野与伊格尼斯总览对齐（匹配误差 {score:.3f}，"
                             f"像素标准差 {contrast:.1f}），请检查地图是否被遮挡或尚未解锁。")
    return x + i + w // 2, y + j + h // 2


def swipe(tasker, stop, start, end, duration):
    check_stop(stop)
    if not tasker.controller.post_swipe(*start, *end, duration).wait().succeeded:
        raise ConnectionError("拖动伊格尼斯地图失败。")


def focus_column(frame, px, py, small):
    # 总览里的传送门、矿标、王座可点开弹窗。选择附近没有图标的地面再横移到目标。
    step = 32 if small else 48
    radius = 16 if small else 24
    ground = ((35, 35, 35), (227, 199, 178), (105, 90, 144), (166, 146, 142),
              (180, 132, 115), (79, 61, 118), (127, 108, 106))
    # 蓝色宫殿的可点击区域比图标大得多，图标外的纯色地面也能触发传送面板。
    b, g, r = frame.astype(int).transpose(2, 0, 1)
    palaces = (b > 180) & (g > 110) & (b - r > 112)
    for offset in sorted(range(-12, 13), key=abs):
        col = px + offset * step
        if not 68 <= col <= 471:
            continue
        margin = step * 2
        if np.count_nonzero(palaces[py-margin:py+margin, max(0, col-margin):col+margin]) > 100:
            continue
        area = frame[py-radius:py+radius, col-radius:col+radius].astype(int)
        base = np.zeros(area.shape[:2], bool)
        for color in ground:
            base |= np.max(np.abs(area - color), axis=2) < 20
        if base.mean() >= 0.98:
            return col, offset
    return None


def horizontal(tasker, stop, direction):
    # 540×960 实测含惯性约移动 307 像素，即 4 格。
    dx = 211 * direction
    x = 270 - dx // 2
    swipe(tasker, stop, (x, 448), (x + dx, 448), 370)
    check_stop(stop, 0.56)
    return map_frame(tasker, stop, positioning=True)


def wait_for_overview(tasker, atlas, point, stop, *, previous_distance=None):
    """每次打开或拖动后只截图，返回同一帧的总览和定位结果。"""
    tx, ty = point
    after_pan = previous_distance is not None
    # 实机拖动后曾连续掉帧，5 秒才恢复画面。只延长观察，不补拖。
    timeout = 8 if after_pan else 5
    deadline = monotonic() + timeout
    action = "拖动总览" if after_pan else "点击小地图"
    error = "未识别到伊格尼斯总览，停止定位。"
    # 打开动画和拖动惯性都计入等待时间。惯性期间底图也能匹配，但坐标仍在变化。
    check_stop(stop, 1.9 if after_pan else 0.5)
    while (now := monotonic()) < deadline:
        frame, paused = wait_for_clear(tasker, capture(tasker.controller), stop, positioning=True)
        if frame is None:
            return None
        deadline += paused
        if overview(tasker, frame) and monotonic() <= deadline:
            try:
                x, y = camera(atlas, frame)
            except ViewNotAligned as exc:
                error = str(exc)
            else:
                if monotonic() > deadline:
                    break
                # 拖动后可能先截到旧帧。未靠近目标时继续观察，不再补拖。
                if not after_pan or abs(x - tx) + abs(y - ty) < previous_distance:
                    return frame, x, y
                error = "未向目标区域移动，停止定位。"
        next_check = min(now + 0.3, deadline)
        check_stop(stop, max(0, next_check - monotonic()))
    raise SystemExit(f"{action}后 {timeout} 秒内{error}")


def locate(tasker, atlas, frame, point, stop):
    """换行、跨区域或采集返回时，先用总览重新定位目标视野。"""
    if not on_map(tasker, frame):
        raise SystemExit("食材扫描已离开地图，未继续拖动。")
    tap(tasker, Rect(439, 125, 12, 12), stop, delay=0)
    tx, ty = point
    # 头像会盖住缩放滑轨的起点或终点。始终保持打开总览时的默认倍率，只在中间平移。
    # 默认倍率每格 12 像素，底图每格 8 像素。拖动含惯性，取屏幕距离的一半再重新定位。
    scale = 1.5
    previous_distance = None
    while True:
        view = wait_for_overview(tasker, atlas, point, stop, previous_distance=previous_distance)
        if view is None:
            return None
        frame, x, y = view
        if abs(tx - x) <= 123 and abs(ty - y) <= 170:
            break
        # 两个方向按同一比例缩短。单独截断横向距离会让长斜拖偏向北侧空白区，无法定位。
        dx, dy = (tx - x) * scale / 2, (ty - y) * scale / 2
        divisor = max(1, abs(dx) / 270, abs(dy) / 398)
        dx, dy = round(dx / divisor), round(dy / divisor)
        x0, y0 = 266 + dx // 2, 455 + dy // 2
        swipe(tasker, stop, (x0, y0), (x0 - dx, y0 - dy), 480)
        previous_distance = abs(x - tx) + abs(y - ty)
    px, py = round(270 + (tx - x) * scale), round(480 + (ty - y) * scale)
    column = focus_column(frame, px, py, small=False)
    if column is None:
        close_overview(tasker, stop)
        return None
    px, offset = column
    tap(tasker, Rect(px - 4, py - 4, 8, 8), stop, delay=0.26)
    frame = map_frame(tasker, stop, positioning=True)
    if frame is None:
        return None
    if not overview(tasker, frame):
        dismissed = dismiss_teleport(tasker, frame, stop)
        if dismissed is not None:
            if overview(tasker, dismissed):
                close_overview(tasker, stop)
            # 打开建筑时白框没有移动，下一视野必须重新定位，不能沿用原拖动位置。
            return None
        raise SystemExit("选取视野后出现未知界面。")
    frame = close_overview(tasker, stop, positioning=True)
    for _ in range(abs(offset)):
        if frame is None or not on_map(tasker, frame) or slime_target(tasker, frame):
            return frame
        frame = horizontal(tasker, stop, 1 if offset > 0 else -1)
    return frame


def next_view(tasker, atlas, frame, previous, point, stop):
    if previous and point[1] == previous[1] and abs(point[0] - previous[0]) == 32:
        return horizontal(tasker, stop, 1 if previous[0] > point[0] else -1)
    return locate(tasker, atlas, frame, point, stop)
