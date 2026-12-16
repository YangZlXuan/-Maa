"""常驻界域，按分钟巡查选中的公会和私聊频道。"""

import logging
import re

import cv2
import numpy as np
from maa.define import Rect
from maa.pipeline import JTemplateMatch
from winrt.windows.globalization import Language
from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
from winrt.windows.media.ocr import OcrEngine
from winrt.windows.storage.streams import Buffer

from check_mumu import capture, recognize, task_time as monotonic
from claim_rewards import button, check_stop, fight_slime, on_map, slime_target, tap


CHANNELS = {"realm": "界域", "guild": "公会", "private": "私聊"}
# 私聊的切换和选中模板只取图标下部与频道名，避开右上角随未读数变化的红色气泡。
CHAT_TABS = (0, 512, 74, 366)
CHECK_INTERVAL = 60
REWARD = "点击矿石后已检测到奖励"
SHARE_TIMEOUT = "传送超时，已跳过本条分享"
logger = logging.getLogger("assistant.mines")


class ChannelUnavailable(RuntimeError):
    """频道未就绪，可以从新画面重新定位，不能沿用旧坐标。"""


def in_channel(tasker, frame, channel):
    if not recognize(tasker, frame, f"{channel}_tab", CHAT_TABS, threshold=0.85).hit:
        return False
    # 私聊标题显示对方昵称，只核对频道和聊天栏，不读取昵称。
    if channel == "private":
        return recognize(tasker, frame, "chat_close", (0, 885, 62, 71)).hit
    return recognize(tasker, frame, f"{channel}_title", (222, 3, 170, 48)).hit


def open_channel(tasker, frame, channel, stop_event):
    if in_channel(tasker, frame, channel):
        return frame
    home = recognize(tasker, frame, "home").hit
    map_visible = on_map(tasker, frame)
    if home or map_visible:
        # 右边的文字可直接触发组队等链接，只点最左边的频道标记。
        tap(tasker, Rect(17, 812, 21, 18), stop_event, delay=0.55)
        frame = capture(tasker.controller)
    if in_channel(tasker, frame, channel):
        return frame
    chat = recognize(tasker, frame, "chat_close", (0, 885, 62, 71)).hit
    tab = None
    if chat:
        # 家园和地图的频道数不同，标签会移动。
        tab = recognize(tasker, frame, f"{channel}_switch", CHAT_TABS, threshold=0.85).box
        if tab:
            tap(tasker, tab, stop_event, delay=0.5)
            frame = capture(tasker.controller)
    if not in_channel(tasker, frame, channel):
        logger.warning("频道定位失败 target=%s home=%s map=%s chat=%s switch=%s",
                       channel, home, map_visible, chat, bool(tab))
        raise ChannelUnavailable(f"未能打开{CHANNELS[channel]}频道，请检查聊天界面。")
    return frame


def realm_scroll_reason(tasker, frame):
    # 只匹配提示末尾的“新消息”，不依赖未读数量，也不读取玩家发言。
    if recognize(tasker, frame, "realm_new", (210, 853, 130, 27), threshold=0.86).hit:
        return "新消息提示"

    # 540×960 下，聊天内容在第 853 行被裁掉，完整气泡下方会留出空隙。
    # 检查头像、文字或气泡轮廓是否一直延伸到裁切线，排除延续到底部的背景纹理。
    strip = frame[849:854, 86:526].astype(np.int16)
    edges = np.max(np.abs(strip[:, 2:] - strip[:, :-2]), axis=2) > 28
    clipped = edges[:-1] & ~edges[-1]
    if np.count_nonzero(clipped.sum(axis=1) >= 3) >= 2:
        return "底部消息未显示完整"
    return ""


def scroll_realm(tasker, frame, stop_event):
    if not in_channel(tasker, frame, "realm"):
        raise ChannelUnavailable("滑动前未确认界域频道。")
    if not realm_scroll_reason(tasker, frame):
        return frame
    # 新气泡滑入时会暂时露出半个头像。游戏自行贴底后就无需手动下翻。
    check_stop(stop_event, 0.2)
    frame = capture(tasker.controller)
    if not in_channel(tasker, frame, "realm"):
        raise ChannelUnavailable("等待聊天动画后未确认界域频道。")
    reason = realm_scroll_reason(tasker, frame)
    if not reason:
        return frame
    # 在聊天列表右侧空白处上滑，向下翻到最新消息，避开消息链接和输入栏。
    check_stop(stop_event)
    if not tasker.controller.post_swipe(510, 719, 510, 539, 270).wait().succeeded:
        raise SystemExit("无法确认界域滚动结果，已停止以免重复操作。")
    logger.info("界域下翻到最新消息，原因=%s", reason)
    check_stop(stop_event, 0.4)
    return capture(tasker.controller)


def mine_link(tasker, frame):
    # 只处理左侧其他玩家的“我在…开采出了<大某矿>”，优先屏幕下方的新分享。
    shares = recognize(tasker, frame, "mine_opened", (195, 66, 191, 807), threshold=0.84)
    for match in sorted(shares.filtered_results, key=lambda m: m.box[1], reverse=True):
        x, y, w, h = match.box
        x += w
        # 三个矿名仅中间一个字不同。绿色文字和下划线与灰色旧矿区分。
        b, g, r = frame[y:y+h+2, x:x+77].transpose(2, 0, 1)
        if np.count_nonzero((g > 180) & (r > 140) & (r < 210) & (b < 130)) < 100:
            continue
        if (recognize(tasker, frame, "mine_sender", (163, y-3, 48, 28), threshold=0.80).hit
                and recognize(tasker, frame, "mine_word", (x-3, y-3, 35, 28), threshold=0.79).hit
                and recognize(tasker, frame, "mine_ore", (x+42, y-3, 39, 28), threshold=0.79).hit):
            return Rect(x, y, 76, h)
    return None


def find_share(tasker, frame, channel, stop_event):
    if not in_channel(tasker, frame, channel):
        raise ChannelUnavailable(f"检查分享时未确认{CHANNELS[channel]}频道。")
    link = mine_link(tasker, frame)
    if channel == "private" and not link:
        # 只查顶部已打开的会话。点击头像下半部，避开右上角的移除按钮。
        contacts = recognize(tasker, frame, "private_contact", (75, 30, 464, 40), threshold=0.85)
        for contact in contacts.filtered_results:
            x = contact.box[0] - 12
            b, g, r = frame[68, x]
            if b < 140 and g > 180 and r > 180:  # 当前会话下方有黄色横线
                continue
            tap(tasker, Rect(x-6, 39, 12, 12), stop_event, delay=0.45)
            frame = capture(tasker.controller)
            if not in_channel(tasker, frame, channel):
                raise ChannelUnavailable("切换会话后未确认私聊频道。")
            link = mine_link(tasker, frame)
            if link:
                break
    if not link:
        return None

    # 新气泡有滑入动画，移动中点旧坐标可能误入另一条组队消息。
    frame = capture(tasker.controller)
    if in_channel(tasker, frame, channel):
        current = mine_link(tasker, frame)
        if current and abs(current.y - link.y) <= 3:
            return current
    return None


def read_text(engine, gray):
    buf = Buffer(gray.size)
    buf.length = gray.size
    memoryview(buf)[:] = gray.tobytes()
    with SoftwareBitmap(BitmapPixelFormat.GRAY8, gray.shape[1], gray.shape[0]) as bitmap:
        bitmap.copy_from_buffer(buf)
        return "".join(engine.recognize_async(bitmap).get().text.split())


def mine_message(engine, frame, clicked=False):
    # 只在点击之后读取游戏飘字。被抢先的分享不占次数，不能用点击量推算上限。
    text = read_text(engine, frame[190:345, :, 1].copy())
    # 飘字叠在聊天气泡上时，OCR 可能把“本周”读成“禾周”，仍可用完整的精矿上限提示确认。
    if "精矿数量已达上限" in text or (
        any(word in text for word in ("本周", "每周", "大矿", "采集次数"))
        and any(word in text for word in ("上限", "次数已满", "次数已用完", "次数不足"))
    ):
        return "已达每周采集上限"
    if "储量耗尽" in text or "已自动取消追踪" in text or "已被采集" in text or "大矿已被" in text:
        return "矿石已被采走"
    # 点击矿石后的掉落提示如“粗炼石x1.91万”，系统 OCR 可能把 1 识别为 l。
    if clicked and re.search(r"[一-龥]{2,}[xX×][0-9lI]", text):
        return REWARD
    return ""


def unobstructed_chat(tasker, frame, channel):
    # 弹窗下的标题仍可能匹配，检查聊天栏左下角的亮度和收起按钮。
    return (in_channel(tasker, frame, channel)
            and frame[900:947, :53].mean() >= 190
            and recognize(tasker, frame, "chat_close", (0, 885, 62, 71)).hit
            and not recognize(tasker, frame, "confirm", (276, 522, 188, 65)).hit)


def follow_share(tasker, engine, channel, stop_event):
    # 跨地图有“是否立即前往<…>”确认，同一地图可能直接显示追踪。
    started = monotonic()
    confirmed = False
    while True:
        check_stop(stop_event, 0.1)
        frame = capture(tasker.controller)
        if not confirmed and recognize(tasker, frame, "mine_travel", (75, 405, 346, 65), threshold=0.89).hit:
            if monotonic() - started >= 20:
                break
            tap(tasker, button(tasker, frame, "confirm", (276, 522, 188, 65)), stop_event, delay=0.3)
            logger.info("确认大矿传送 channel=%s", channel)
            confirmed = True
            continue
        # 落地第一帧交给采集流程，先看史莱姆，再读矿石提示。
        if on_map(tasker, frame):
            logger.info("已进入大矿地图 channel=%s", channel)
            return frame, ""
        message = mine_message(engine, frame)
        if message:
            return frame, message
        elapsed = monotonic() - started
        # 同屏其他绿色分享可能一直存在，不能据此判定本次传送仍在进行。
        if (not confirmed and elapsed > 1.5 and (elapsed >= 20 or not mine_link(tasker, frame))
                and unobstructed_chat(tasker, frame, channel)):
            return frame, SHARE_TIMEOUT if elapsed >= 20 else "分享已失效"
        if elapsed >= 20:
            break
    raise SystemExit("未确认大矿传送结果，已停止。请检查游戏画面。")


def ore_targets(tasker, frame, *, full_gold=False):
    # 倒计时临近结束时黄色圆心变小，周矿还要核对下方的剩余次数条。金矿托管沿用原阈值。
    timers = recognize(tasker, frame, "mine_timer", (35, 85, 505, 632 if full_gold else 600),
                       threshold=0.70 if full_gold else 0.55)
    for timer in timers.filtered_results:
        x, y, w, h = timer.box
        cx, cy = x + w // 2 - 26, y + h // 2 + 32
        if (cx > 370 and cy < 232) or (cx < 210 and cy > 641):
            continue
        b, g, r = frame[cy+12:cy+33, max(0, cx-26):cx+26].transpose(2, 0, 1)
        bar = (b < 137) & (g > 174) & (r > 165)
        if full_gold:
            # 自己采过的矿仍留给其他玩家，但下方次数条已不满。只采满格的金色矿石。
            b, g, r = frame[cy-21:cy+12, cx-23:cx+23].transpose(2, 0, 1)
            if np.count_nonzero((r > 195) & (g > 146) & (b < 145)) < 60:
                continue
        if np.count_nonzero(bar.sum(axis=1) >= (32 if full_gold else 11)) >= 2:
            yield Rect(cx-8, cy-8, 16, 16)


def ore_target(tasker, frame, *, full_gold=False):
    return next(ore_targets(tasker, frame, full_gold=full_gold), None)


def mine_pointer(tasker, frame):
    # 视野外的矿石共用浅底深边的指引，遮掉中间随矿种变化的图案。
    # 只扫描四条边，避免整幅地图的遮罩匹配拖慢寻路。
    for edge in ((455, 0, 85, 960), (0, 0, 85, 960), (0, 0, 540, 85), (0, 875, 540, 85)):
        params = JTemplateMatch(template=["mine_pointer.png", "mine_pointer_sand.png"], roi=edge,
                                green_mask=True, threshold=[0.76, 0.76], order_by="Score")
        job = tasker.post_recognition("TemplateMatch", params, frame).wait()
        if not job.succeeded:
            raise SystemExit("识别地图大矿指引失败。")
        for match in job.get().nodes[0].recognition.filtered_results:
            x, y, w, h = match.box
            # 同屏的活动图标也有发光外圈，但里面没有矿石指引的灰白底色。
            icon = frame[y+6:y+35, x+6:x+35]
            if np.count_nonzero((icon.min(axis=2) > 198) & (icon.max(axis=2) < 241) & (np.ptp(icon, axis=2) < 8)) >= 95:
                return Rect(x, y, w, h)
    return None


def collect_mine(tasker, engine, frame, stop_event, report):
    deadline = monotonic() + 15
    followed = False
    target = None
    collected = []
    total = 0
    # 落地时镜头会移动。等镜头停下再找矿，奇遇可以立即点击。
    locate_at = monotonic() + 0.4
    while True:
        check_stop(stop_event)
        # 奖励飘字和奇遇可能同帧出现。先点史莱姆，保留原帧供 OCR 读取。
        original = frame
        slime = slime_target(tasker, frame)
        if slime:
            started = monotonic()
            frame = fight_slime(tasker, slime, stop_event, report)
            deadline += monotonic() - started
        result = mine_message(engine, original, target is not None or bool(collected))
        if result == "已达每周采集上限":
            return frame, result
        if result == "矿石已被采走" and (target is not None or not collected):
            return frame, result
        if target is not None and result == REWARD:
            collected.append(target)
            logger.info("本次分享已确认采集 %d 处大矿", len(collected))
            target = None
            # 等奖励飘字消退，同时观察这次采集触发的奇遇。
            locate_at = monotonic() + 3
            deadline = locate_at + 15
        elif slime:
            # 奇遇会打断寻路，战后只按新画面重新定位未确认的目标。
            followed = False
            target = None
            locate_at = max(locate_at, monotonic() + 0.4)
        now = monotonic()
        if now >= deadline:
            break
        locating = target is None and now >= locate_at
        # 上一处的飘字仍在时不能把它算作下一处的奖励。
        if locating and collected and (len(collected) >= total or result):
            break
        if locating and on_map(tasker, frame):
            # 以首次看到的可采矿数为限。镜头可能已移动，每次都从当前画面选矿。
            visible = list(ore_targets(tasker, frame))
            if not collected:
                total = len(visible)
            for box in visible:
                if any(abs(box.x - old.x) < box.w and abs(box.y - old.y) < box.h for old in collected):
                    continue
                target = box
                break
            if target is not None:
                tap(tasker, target, stop_event, delay=0.15)
                logger.info("已点击可采集矿石，本次分享第 %d 处", len(collected) + 1)
            elif collected:
                break
            elif not followed:
                pointer = mine_pointer(tasker, frame)
                if pointer:
                    tap(tasker, pointer, stop_event, delay=0.25)
                    logger.info("已点击矿石指引")
                    followed = True
        check_stop(stop_event, 0.15)
        frame = capture(tasker.controller)
    if target is not None:
        return frame, "已点击矿石，未确认采集结果"
    if collected:
        return frame, REWARD if len(collected) == 1 else f"本次分享已确认采集 {len(collected)} 处大矿"
    return frame, "已点击矿石指引，未确认采集结果" if followed else "当前视野内未找到可采集的大矿"


def watch_mines(tasker, report, stop_event, channels, count=0):
    engine = OcrEngine.try_create_from_language(Language("zh-Hans"))
    if engine is None:
        raise SystemExit("系统未启用文字识别，请安装 Windows 中文 OCR。")
    frame = capture(tasker.controller)
    slime = slime_target(tasker, frame)
    if slime:
        frame = fight_slime(tasker, slime, stop_event, report)
    frame = open_channel(tasker, frame, "realm", stop_event)
    extra = channels[1:]
    names = "、".join(CHANNELS[c] for c in extra)
    next_check = monotonic() + CHECK_INTERVAL
    plan = f"每分钟检查{names}。" if extra else "仅监视界域。"
    first_scan = True
    skipped = None
    while True:
        check_stop(stop_event)
        # 同一个设备顺序操作。采集中的角色不被定时切换打断。
        checking_extras = bool(extra) and monotonic() >= next_check
        if checking_extras:
            next_check = monotonic() + CHECK_INTERVAL
        else:
            frame = scroll_realm(tasker, frame, stop_event)
        for channel in (extra if checking_extras else ("realm",)):
            if checking_extras:
                frame = open_channel(tasker, frame, channel, stop_event)
            link = find_share(tasker, frame, channel, stop_event)
            if first_scan:
                # 连续恢复的额度在确实能读到频道后才重置。
                report("mines", "monitoring", count, f"已打开界域频道，{plan}")
                first_scan = False
            if not link:
                continue
            # 公会和私聊按分钟巡查。常驻界域中，新消息会把刚才的分享向上推，
            # 直接比对发送者和矿名，避免旧链接换了坐标又被点击。
            if not checking_extras and skipped is not None:
                y, share, until = skipped
                area = frame[link.y-38:link.y+22, 166:425]
                if (link.y <= y + 3 and monotonic() < until
                        and cv2.matchTemplate(area, share, cv2.TM_CCOEFF_NORMED).max() >= 0.93):
                    continue
                skipped = None
            before = frame
            tap(tasker, link, stop_event, delay=0.15)
            count += 1
            report("mines", "running", count, f"已点击{CHANNELS[channel]}的大矿分享，正在查看追踪状态。")
            frame, result = follow_share(tasker, engine, channel, stop_event)
            if not checking_extras and result in (SHARE_TIMEOUT, "分享已失效", "矿石已被采走"):
                share = before[link.y-35:link.y+19, 166:425].copy()
                skipped = link.y, share, monotonic() + CHECK_INTERVAL
            if not result:
                frame, result = collect_mine(tasker, engine, frame, stop_event, report)
            if result == "已达每周采集上限":
                report("mines", "done", count, "已达到每周采集上限，监视结束。")
                return
            report("mines", "running", count, f"{result}。")
            if not checking_extras:
                frame = open_channel(tasker, frame, "realm", stop_event)
        if checking_extras:
            frame = open_channel(tasker, frame, "realm", stop_event)
            report("mines", "checked", count, f"已检查{names}，返回界域继续监视。")
        check_stop(stop_event, 0.18)
        frame = capture(tasker.controller)
