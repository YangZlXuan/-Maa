"""界域副本招募。只加入选定的副本与难度，已入队时由队长发起下一局。"""

import re
from time import monotonic

import cv2
from maa.define import Rect
from winrt.windows.globalization import Language
from winrt.windows.media.ocr import OcrEngine

from check_mumu import capture, recognize
from claim_rewards import button, check_stop, fight_slime, on_map, slime_target, tap
from dungeon_links import find_link
from weekly_mines import in_channel, open_channel, read_text, scroll_realm


CONFIRM = (276, 522, 188, 65)
REWARD_BUTTON = (286, 878, 223, 71)
REWARDS = (0, 595, 173, 132)
PARTY_FLAG = (14, 175, 61, 180)
LEADER_WAIT = 90
JOIN_SETTLE = 2


def title(text):
    return re.sub(r"[·•・.。\s]", "", text)


def match_target(text, targets):
    return next((t for t in targets if title(text) == t["name"] + t["difficulty"]), None)


def invite_text(engine, frame):
    # 蓝色通道保留橙色昵称和黑色正文的对比度。放大整段文字，保留换到第二行的“伍”。
    band = cv2.resize(frame[389:494, 76:458, 0], None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    return read_text(engine, band)


def party(tasker, frame):
    # 队伍头像下方的小旗随队员数量移动。单人地图左上角的大旗不在此范围内。
    return recognize(tasker, frame, "dungeon_party", PARTY_FLAG, threshold=0.83).box


def solo_map(tasker, frame):
    # 入队传送时地图会先于队友头像出现。只有单人地图左上的大旗能确认已离队。
    return recognize(tasker, frame, "ignis_flag", (20, 93, 48, 52)).hit


def leave_team(tasker, flag, stop):
    tap(tasker, flag, stop, delay=0.65)
    frame = capture(tasker.controller)
    # 队长位在第一行。仅允许点击队员自己那一行的退出图标。
    if not recognize(tasker, frame, "dungeon_team", (200, 180, 131, 80)).hit:
        raise SystemExit("未识别到队伍面板，未执行退队。")
    exits = recognize(tasker, frame, "dungeon_exit", (434, 399, 64, 290)).filtered_results
    if len(exits) != 1:
        raise SystemExit("无法确认唯一的队员退队按钮，已停止。")
    tap(tasker, Rect(*exits[0].box), stop, delay=0.7)
    deadline = monotonic() + 20
    while monotonic() < deadline:
        check_stop(stop, 0.3)
        frame = capture(tasker.controller)
        if in_channel(tasker, frame, "realm"):
            return
        if (on_map(tasker, frame) and solo_map(tasker, frame)) or (
            recognize(tasker, frame, "home").hit and not party(tasker, frame)
        ):
            return
    raise SystemExit("未确认已退出队伍，请检查游戏画面。")


def stable_link(tasker, engine, frame, targets):
    first = find_link(tasker, engine, frame, targets)
    if first is None:
        return None
    # 招募气泡滑动时，旧坐标可能指向另一支队伍。
    frame = capture(tasker.controller)
    if in_channel(tasker, frame, "realm"):
        current = find_link(tasker, engine, frame, targets)
        if current and first[:2] == current[:2] and abs(current[2].y - first[2].y) <= 3:
            return current
    return None


def apply_team(tasker, engine, link, stop):
    name, difficulty, box = link
    # 等待确认框展开，避免在缩放动画中截取尚未定型的小字。
    tap(tasker, box, stop, delay=0.8)
    frame = capture(tasker.controller)
    if in_channel(tasker, frame, "realm"):
        note = read_text(engine, frame[209:300, :, 1].copy())
        if "未解锁" in note:
            return "尚未解锁"
        if any(word in note for word in ("已满", "满员", "已解散", "已失效", "不存在", "无法加入")):
            return "队伍已不可加入"
        return "未出现申请确认框"

    # 同一次 OCR 核对申请文案和目标，换行时前缀像素位置会变化。
    text = title(invite_text(engine, frame)).rstrip("？?")
    if not text.startswith("是否申请加入"):
        raise SystemExit("未识别到“是否申请加入”提示，未确认入队申请。")
    if not text.endswith(f"的{name}{difficulty}队伍"):
        raise SystemExit(f"申请弹窗与「{name}·{difficulty}」不符，未确认入队。")
    tap(tasker, button(tasker, frame, "confirm", CONFIRM), stop, delay=JOIN_SETTLE)
    return ""


def ready_target(tasker, engine, frame, targets):
    accept = recognize(tasker, frame, "dungeon_accept", (307, 786, 181, 80)).box
    if not accept or not recognize(tasker, frame, "dungeon_enter", (0, 34, 245, 76), threshold=0.87).hit:
        return None, None
    text = read_text(engine, frame[34:117, 16:524, 1].copy())
    return match_target(text.removeprefix("进入"), targets), accept


def reward_left(engine, frame):
    line = read_text(engine, cv2.resize(frame[846:887, 292:449, 1], None, fx=2, fy=2,
                                      interpolation=cv2.INTER_CUBIC))
    match = re.search(r"领奖次数[：:]?(\d+)/(\d+)", line)
    if match and int(match[1]) <= int(match[2]):
        return int(match[1])
    raise SystemExit("无法确认每日副本领奖次数，已保留结算页面。")


def settle(tasker, engine, frame, stop, claim_rewards):
    """领取和放弃使用不同的确认文字。每一步只发一次点击。"""
    # 只认队友下方的白底单赞按钮，已互赞的黄色双赞不再点。
    likes = recognize(tasker, frame, "dungeon_like", (30, 596, 480, 44), threshold=0.88)
    for index, like in enumerate(likes.filtered_results):
        if index and not recognize(tasker, frame, "dungeon_like", tuple(like.box), threshold=0.88).hit:
            continue
        tap(tasker, Rect(*like.box), stop, delay=0.5)
        frame = capture(tasker.controller)
        if not recognize(tasker, frame, "dungeon_rewards", REWARDS).hit:
            raise SystemExit("点赞后已离开副本结算画面，停止操作。")
    if recognize(tasker, frame, "dungeon_exhausted", REWARD_BUTTON).hit:
        tap(tasker, button(tasker, frame, "back"), stop, delay=0.7)
        return "领奖次数耗尽，已返回"
    claimed = recognize(tasker, frame, "dungeon_claimed", REWARD_BUTTON).hit
    if not claimed and claim_rewards and reward_left(engine, frame) > 0:
        tap(tasker, button(tasker, frame, "dungeon_claim", REWARD_BUTTON), stop, delay=0.65)
        frame = capture(tasker.controller)
        if not recognize(tasker, frame, "dungeon_claim_once", (75, 366, 390, 74)).hit:
            raise SystemExit("未确认仅消耗 1 次领奖次数，未点击确定。")
        tap(tasker, button(tasker, frame, "confirm", CONFIRM), stop, delay=1.8)
        frame = capture(tasker.controller)
        if not recognize(tasker, frame, "dungeon_claimed", REWARD_BUTTON).hit:
            raise SystemExit("未确认副本奖励已领取，停止操作以免重复扣次。")
        claimed = True
    tap(tasker, button(tasker, frame, "back"), stop, delay=0.7)
    if not claimed:
        frame = capture(tasker.controller)
        if recognize(tasker, frame, "dungeon_skip", (75, 393, 401, 95)).hit:
            tap(tasker, button(tasker, frame, "confirm", CONFIRM), stop, delay=0.4)
    return "已领取奖励" if claimed else "已跳过领奖"


def battle_stage(tasker, frame):
    # 只匹配固定的“掉落奖励”“战斗准备倒计时”“副本房间地图”文字，不依赖场景背景。
    if recognize(tasker, frame, "dungeon_rewards", REWARDS).hit:
        return "结算"
    if recognize(tasker, frame, "dungeon_prepare", (110, 140, 266, 85), threshold=0.87).hit:
        return "准备"
    if recognize(tasker, frame, "dungeon_room", (174, 196, 213, 91), threshold=0.86).hit:
        return "房间投票"
    return ""


def battle_round(engine, frame):
    # 回合数随进度变化。只读顶部文字，不把录像键、角色或怪物外观当作开战依据。
    band = cv2.resize(frame[16:43, 226:360, 1], None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    text = read_text(engine, band)
    return text if re.fullmatch(r"回合[：:]?\d+/\d+", text) else ""


def battle(tasker, engine, targets, stop, report, count, claim_rewards, *, first_frame=None):
    accepted_at = monotonic()
    deadline = accepted_at + 900
    joined_midway = first_frame is not None
    prepared = room = False
    while monotonic() < deadline:
        if first_frame is None:
            check_stop(stop, 0.45)
            frame = capture(tasker.controller)
        else:
            frame, first_frame = first_frame, None
        stage = battle_stage(tasker, frame)
        if stage == "结算":
            if not any(recognize(tasker, frame, icon, REWARD_BUTTON).hit for icon in
                       ("dungeon_exhausted", "dungeon_claim", "dungeon_claimed")):
                continue  # 结算动画尚未显示按钮
            # 压暗标题周围的装饰，避免把左侧花纹读成“每”。仍须完整匹配本局名称和难度。
            _, heading = cv2.threshold(frame[7:86, 22:518, 1], 130, 255, cv2.THRESH_TOZERO)
            name = read_text(engine, heading)
            target = match_target(name, targets)
            if not target:
                expected = "、".join(t["name"] + "·" + t["difficulty"] for t in targets)
                raise SystemExit(f"未能核对「{expected}」结算页，识别到「{name or '空白'}」，请手动检查。")
            label = target["name"] + "·" + target["difficulty"]
            report("dungeons", "win", count + 1, f"已通关「{label}」。")
            outcome = settle(tasker, engine, frame, stop, claim_rewards)
            report("dungeons", "running", count + 1, f"{outcome}，正在返回队伍。")
            return count + 1
        if stage == "准备":
            # 中途接管时可能已经准备。只匹配按钮中间的两个字，排除“取消准备”的右半边。
            ready = recognize(tasker, frame, "dungeon_ready", (233, 677, 74, 81)).box
            if ready and not prepared:
                # 准备后变为“取消准备”，不可再次点击。
                tap(tasker, ready, stop, delay=0.3)
                prepared = True
            room = False
        elif stage == "房间投票" and not room:
            room = True
            prepared = False
            report("dungeons", "running", count, "副本房间投票中，等待队伍自动前进。")
        # 点击接受后，队友还在确认，原地图和聊天可能短暂露出来。
        elif not stage and (room or prepared or joined_midway or monotonic() - accepted_at >= 20) and (
            on_map(tasker, frame) or in_channel(tasker, frame, "realm") or recognize(tasker, frame, "home").hit
        ):
            report("dungeons", "running", count, "已离开副本，未确认通关。")
            return count
    raise SystemExit("副本战斗超过 15 分钟仍未识别结算，请检查游戏。")


def watch_dungeons(tasker, report, stop_event, targets, *, claim_rewards=False):
    engine = OcrEngine.try_create_from_language(Language("zh-Hans"))
    if engine is None:
        raise SystemExit("请安装 Windows 中文 OCR，以便核对副本和难度。")

    count = 0
    phase = ""
    previous = None
    pending_until = 0
    waiting_since = None
    solo_since = None
    # 切场景允许短暂黑屏。未知画面不点击，也不重新发送申请或领奖操作。
    loading_until = monotonic() + 12
    while True:
        check_stop(stop_event, 0.25)
        frame = capture(tasker.controller)
        target, accept = ready_target(tasker, engine, frame, targets)
        chat = in_channel(tasker, frame, "realm")
        map_visible = home = False
        chat_visible = chat
        stage = ""
        if not accept and not chat:
            map_visible = on_map(tasker, frame)
            home = recognize(tasker, frame, "home").hit
            if not map_visible and not home:
                chat_visible = recognize(tasker, frame, "chat_close", (0, 885, 62, 71)).hit
                if not chat_visible:
                    stage = battle_stage(tasker, frame)
                    if not stage and (round_text := battle_round(engine, frame)):
                        stage = f"战斗（{round_text}）"
        if stage == "结算" and phase == "returning":
            # 点击返回后结算动画可能仍在。不要重复计数、点赞或领奖。
            if monotonic() >= loading_until:
                raise SystemExit("结算后未能返回队伍，请检查画面。")
            continue
        if accept:
            solo_since = None
            if not target:
                if phase != "skip":
                    report("dungeons", "running", count, "队长发起的副本与所选组合不符或未识别，不接受。")
                phase = "skip"
                continue
            label = target["name"] + "·" + target["difficulty"]
            tap(tasker, accept, stop_event, delay=0.55)
            report("dungeons", "running", count, f"已接受「{label}」，等待战斗和结算。")
        elif stage:
            report("dungeons", "running", count, f"已从副本{stage}画面接管，结算时核对所选副本和难度。")
        if accept or stage:
            # 本次接受过邀请时只允许结算该局。中途启动时从玩家勾选的组合中匹配。
            count = battle(tasker, engine, [target] if accept else targets, stop_event, report,
                           count, claim_rewards, first_frame=None if accept else frame)
            phase = "returning"
            waiting_since = None
            solo_since = None
            previous = None
            pending_until = 0
            loading_until = monotonic() + 20
            continue

        if phase == "closed_chat" and chat_visible:
            if monotonic() >= loading_until:
                raise SystemExit("未能收起聊天核对队伍状态，已停止。")
            continue
        if chat_visible and (waiting_since is not None or phase in ("pending", "returning")):
            # 界域和队伍聊天都会挡住小旗。只收起一次，不在队伍状态未明时切换频道。
            tap(tasker, button(tasker, frame, "chat_close", (0, 885, 62, 71)), stop_event, delay=0.5)
            phase = "closed_chat"
            solo_since = None
            loading_until = monotonic() + 12
            continue
        if not chat:
            if map_visible or home:
                slime = slime_target(tasker, frame)
                if slime:
                    fight_slime(tasker, slime, stop_event, report)
                    continue
                flag = party(tasker, frame)
                if flag:
                    solo_since = None
                    if waiting_since is None:
                        waiting_since = monotonic()
                    elif monotonic() - waiting_since >= LEADER_WAIT:
                        leave_team(tasker, flag, stop_event)
                        report("dungeons", "running", count, f"等待队长满 {LEADER_WAIT} 秒，已退出队伍，返回界域。")
                        waiting_since = None
                        phase = "left"
                        continue
                    if phase != "team":
                        report("dungeons", "running", count, f"已在队伍中，等待队长开启所选副本，最多 {LEADER_WAIT} 秒。")
                    phase = "team"
                    pending_until = 0
                    loading_until = monotonic() + 12
                    continue
                if monotonic() < pending_until:
                    loading_until = monotonic() + 12
                    continue
                if map_visible and not solo_map(tasker, frame):
                    solo_since = None
                    if monotonic() >= loading_until:
                        raise SystemExit("未能确认队伍状态，未打开界域，请检查左上角队伍标志。")
                    continue
                if waiting_since is not None or phase in ("returning", "closed_chat"):
                    # 换人和传送时单人图标也可能短暂闪现。保持原来的队长等待计时。
                    if solo_since is None:
                        solo_since = monotonic()
                    if monotonic() - solo_since < JOIN_SETTLE:
                        continue
            elif not chat_visible:
                solo_since = None
                if monotonic() < loading_until:
                    continue
                raise SystemExit("未识别到队伍、地图或界域聊天，请检查游戏画面。")
            frame = open_channel(tasker, frame, "realm", stop_event)
        if waiting_since is not None:
            previous = None
            report("dungeons", "running", count, "队伍已解散或已离队，返回界域。")
        waiting_since = None
        solo_since = None
        loading_until = monotonic() + 12
        if monotonic() < pending_until:
            continue  # 等待队长回复，期间仍可识别开战倒计时。
        if phase != "realm":
            report("dungeons", "monitoring", count, "正在界域监视所选副本的绿色招募链接。")
            phase = "realm"
        frame = scroll_realm(tasker, frame, stop_event)
        if not in_channel(tasker, frame, "realm"):
            continue
        link = stable_link(tasker, engine, frame, targets)
        if not link:
            previous = None
            continue
        # 申请被拒或队伍已满时，仍为绿色的同一条招募不能每帧重复申请。
        if previous == link[:2]:
            continue
        previous = link[:2]
        name, difficulty, _ = link
        reason = apply_team(tasker, engine, link, stop_event)
        if reason:
            report("dungeons", "running", count, f"「{name}·{difficulty}」{reason}，跳过此招募。")
            if reason == "尚未解锁":
                targets = [t for t in targets if (t["name"], t["difficulty"]) != previous]
                if not targets:
                    raise SystemExit("所选副本难度均未解锁，请先解锁后再启动。")
            continue
        report("dungeons", "running", count, f"已申请「{name}·{difficulty}」，等待队长同意。")
        phase = "pending"
        pending_until = monotonic() + 60
