# /// script
# requires-python = ">=3.10"
# dependencies = ["MaaFw==6.0.0", "numpy"]
# ///
"""在家园时，从项目根目录运行 uv run scripts/claim_rewards.py。委托会交出已有材料，只用当日免费额度。"""

from threading import Event
from time import monotonic

import numpy as np
from maa.define import Rect
from maa.pipeline import JColorMatch, JTemplateMatch

from check_mumu import capture, click, connect, recognize, single_input


PAGES = {"daily": "日常", "weekly": "周常", "commission": "委托", "achievement": "成就"}
TABS = (110, 881, 420, 68)
SCROLL_MODES = {"free": "不用卷轴", "bounty": "仅重金悬赏", "all": "全部委托"}


class Stopped(Exception):
    """用户停止运行，保留当前游戏画面。"""


def check_stop(stop_event, delay=0):
    if stop_event.wait(delay):
        raise Stopped("已停止，请手动返回家园后再运行。")


def tap(tasker, box, stop_event, delay=1.25):
    # 点击前再检查一次，避免在识别按钮期间收到停止请求后仍然操作。
    check_stop(stop_event)
    click(tasker, box, delay=0)
    check_stop(stop_event, delay)


def button(tasker, frame, name, roi=None):
    box = recognize(tasker, frame, name, roi).box
    if box is None:
        raise SystemExit(f"未找到按钮 {name}，停止操作。")
    return box


def read_page(tasker, page):
    frame = capture(tasker.controller)
    # 弹窗遮罩下标题仍可能匹配，必须同时确认标题栏未变暗。
    if frame[10:60, 260:300].mean() < 205 or not recognize(
        tasker, frame, page, (0, 0, 184, 78), threshold=0.97
    ).hit:
        raise SystemExit(f"未确认「{PAGES[page]}」任务页或有弹窗，停止操作。")
    button(tasker, frame, "back")
    return frame


def free_quota(tasker, frame):
    # 免费次数用完后，整行变成灰底白字；右上角的卷轴库存不作为额度。
    bar = (150, 77, 235, 37)
    if recognize(tasker, frame, "limit_0", bar, threshold=0.99).hit:
        return 0
    if recognize(tasker, frame, "daily_limit", bar).hit:
        for n in range(4, 0, -1):
            if recognize(tasker, frame, f"limit_{n}", (326, 77, 51, 37), threshold=0.99).hit:
                return n
    raise SystemExit("无法确认今日免费委托次数，停止操作。")


def has_scroll(tasker, frame):
    # 右上角库存单独显示。只在数字居中时匹配单个 0，避免将 10 误读为 0。
    if not recognize(tasker, frame, "scroll_icon", (444, 22, 47, 39)).hit:
        raise SystemExit("无法识别委托卷轴库存，已停止。")
    if recognize(tasker, frame, "scroll_zero", (493, 31, 14, 18), threshold=0.87).hit:
        return False
    if frame[32:48, 482:518, 1].max() < 190:
        raise SystemExit("无法确认卷轴数量，已停止。")
    return True


def is_bounty(tasker, frame, box):
    # 双列卡片会在提交后重排，必须按本次按钮位置检查同一卡片左上角。
    roi = (box.x + box.w // 2 - 132, box.y - 239, 99, 36)
    return recognize(tasker, frame, "bounty", roi, threshold=0.86).hit


def submission(tasker, frame, paid=False, bounty_only=False):
    # 卷轴按钮带有卷轴图案和数字 1，文字位置与免费提交不同。
    name = "submit_scroll" if paid else "submit"
    top = 355 if bounty_only else 251
    matches = recognize(tasker, frame, name, (15, top, 510, 867 - top), threshold=0.88)
    for match in matches.filtered_results:
        box = Rect(*match.box)
        if bounty_only and not is_bounty(tasker, frame, box):
            continue
        # 材料或击杀数达标时，卡片左下图标才会出现黄色对勾。
        tick = JColorMatch(
            lower=[[200, 200, 95]], upper=[[212, 214, 110]],
            roi=(box.x - (46 if paid else 71), box.y - 134, 38, 32), count=240,
        )
        job = tasker.post_recognition("ColorMatch", tick, frame).wait()
        if not job.succeeded:
            raise SystemExit("委托材料状态识别失败。")
        if job.get().nodes[0].recognition.hit:
            return box
    return None


def commission_target(tasker, frame, bounty_only):
    targets = recognize(tasker, frame, "commission_go", (15, 355, 510, 512), threshold=0.89)
    for target in targets.filtered_results:
        box = Rect(*target.box)
        if bounty_only and not is_bounty(tasker, frame, box):
            continue
        # 悬赏标题比普通标题低一行，两种卡片都可能要求收集或打怪。
        title = (box.x - 80, box.y - 237, 53, 60)
        if recognize(tasker, frame, "commission_collect", title, threshold=0.85).hit:
            return box, "采集"
        if any(recognize(tasker, frame, name, title, threshold=0.85).hit
               for name in ("hunt_eliminate", "hunt_clear")):
            return box, "击杀"
    return None


def open_tasks(tasker, frame, stop_event):
    if not recognize(tasker, frame, "home").hit:
        raise SystemExit("请从家园界面开始。")
    tap(tasker, button(tasker, frame, "menu"), stop_event)
    frame = capture(tasker.controller)
    button(tasker, frame, "back")
    tap(tasker, button(tasker, frame, "tasks"), stop_event)
    return read_page(tasker, "daily")


def on_map(tasker, frame):
    back = recognize(tasker, frame, "back").hit
    menu = recognize(tasker, frame, "menu").hit
    if back and menu:
        return True
    # 远距离拖图时，指引和头像可同时盖住返回键与菜单，改用地图两端的探索图标和旗帜确认。
    # 720×1280 缩放后探索图标实测约 0.916，仅放宽此图标，旗帜仍用原阈值。
    return (recognize(tasker, frame, "ignis_apple", (368, 880, 70, 72), threshold=0.90).hit
            and recognize(tasker, frame, "ignis_flag", (20, 93, 48, 52)).hit)


def slime_target(tasker, frame):
    if not on_map(tasker, frame):
        return None
    # 只匹配身体，绿色遮罩排除地形、阴影、翅膀动画和截图标注。
    params = JTemplateMatch(
        template=["slime.png", "slime_left.png"], roi=(0, 90, 540, 660),
        green_mask=True, threshold=[0.80, 0.80], order_by="Score",
    )
    job = tasker.post_recognition("TemplateMatch", params, frame).wait()
    if not job.succeeded:
        raise SystemExit("无法识别地图中的彩色史莱姆。")
    for match in job.get().nodes[0].recognition.filtered_results:
        box = Rect(*match.box)
        # 共享矿点附近会出现其他玩家的史莱姆，右上角带灰色禁止标记。
        marker = (min(box.x + 49, 509), box.y - 59, 31, 31)
        if not recognize(tasker, frame, "slime_blocked", marker, threshold=0.50).hit:
            return box
    return None


def fight_slime(tasker, box, stop_event, report, *, wait_for_invite=None):
    # 只点一次，角色会自动寻路攻击。打完后再恢复原任务。
    check_stop(stop_event)
    report("slime", "fighting", 0, "发现星光史莱姆，优先攻击。")
    # 已接管奇遇后即使原任务停止，也要先完成这一次点击。
    click(tasker, box, delay=0)
    return wait_for_slime(tasker, stop_event, report, wait_for_invite=wait_for_invite)


def wait_for_slime(tasker, stop_event, report, *, wait_for_invite=None):
    check_stop(stop_event, 2)
    deadline = monotonic() + 60
    started = closed = False
    while monotonic() < deadline:
        check_stop(stop_event, 0.25)
        frame = capture(tasker.controller)
        # 食材采集时，邀请条可能恰好盖住“开始战斗”。其他任务沿用原流程。
        if wait_for_invite is not None:
            frame, paused = wait_for_invite(tasker, frame, stop_event)
            deadline += paused
        if on_map(tasker, frame) and not slime_target(tasker, frame):
            report("slime", "watching", 0, "已回到地图，继续自动守候。")
            return frame
        # 成群奇遇可能停在预备页。必须同帧确认星光史莱姆和按钮，不能启动普通战斗。
        if not started and not closed:
            start = recognize(tasker, frame, "slime_start", (150, 675, 240, 85)).box
            if start and recognize(tasker, frame, "slime_battle", (15, 155, 510, 272), threshold=0.87).hit:
                tap(tasker, start, stop_event, delay=0.5)
                started = True
                deadline = monotonic() + 120
                report("slime", "fighting", 0, "已确认星光史莱姆，开始战斗。")
                continue
        if not closed and recognize(tasker, frame, "slime_result", (32, 127, 405, 101), threshold=0.88).hit:
            if recognize(tasker, frame, "slime_dismiss", (126, 848, 293, 107)).hit:
                tap(tasker, Rect(253, 849, 28, 22), stop_event, delay=0.5)
                closed = True
                report("slime", "fighting", 0, "已关闭星光史莱姆奖励页。")
    raise SystemExit("点击史莱姆后未确认回到地图，请检查游戏画面。")


def watch_slimes(tasker, report, requested):
    """空闲时守候，收到任务请求就交还设备。"""
    while True:
        check_stop(requested)
        box = slime_target(tasker, capture(tasker.controller))
        if box:
            fight_slime(tasker, box, requested, report)
        check_stop(requested, 0.15)


def wait_for_map(tasker, stop_event, report, entering):
    # 地图加载和结算期间只观察屏幕，不重复发送“前往”或“开始托管”。
    deadline = monotonic() + 20
    while monotonic() < deadline:
        check_stop(stop_event, 0.15)
        frame = capture(tasker.controller)
        if entering:
            slime = slime_target(tasker, frame)
            if slime:
                started = monotonic()
                frame = fight_slime(tasker, slime, stop_event, report)
                deadline += monotonic() - started
            if recognize(tasker, frame, "hunt_gear", (166, 612, 72, 117)).hit:
                return frame
        elif recognize(tasker, frame, "home").hit:
            return frame
    raise SystemExit("未找到委托追踪齿轮。" if entering else "从委托地图返回家园超时。")


def auto_running(frame, gear):
    # 托管时齿轮变白，外圈出现转动的黄色弧线。寻路期间任务数可能尚未变化。
    b, g, r = frame[gear.y:gear.y + gear.h, gear.x:gear.x + gear.w].astype(int).transpose(2, 0, 1)
    return np.count_nonzero((g - b > 50) & (r - b > 50)) >= 20 and np.count_nonzero(b > 209) >= 50


def start_commission_auto(tasker, gear, gathering, stop_event):
    # 初次和奇遇后都使用游戏按剩余目标数给出的默认值，不调整次数。
    tap(tasker, gear, stop_event)
    frame = capture(tasker.controller)
    button(tasker, frame, "auto_title", (172, 200, 194, 181))
    if gathering:
        button(tasker, frame, "gather_current", (172, 376, 196, 60))
        button(tasker, frame, "gather_count", (68, 471, 218, 52))
    else:
        button(tasker, frame, "kill_count", (172, 443, 196, 71))
    button(tasker, frame, "auto_energy", (68, 421, 218, 142))
    tap(tasker, button(tasker, frame, "auto_start", (152, 602, 235, 116)), stop_event, delay=0.15)


def map_commission(tasker, frame, activity, report, count, stop_event):
    # 收集会询问“是否进入…进行探索”，不对通用确认弹窗或购买提示点确定。
    gathering = activity == "采集"
    if gathering:
        button(tasker, frame, "gather_enter", (95, 408, 160, 61))
        button(tasker, frame, "gather_explore", (252, 408, 190, 61))
    if gathering or recognize(tasker, frame, "enter_map", (131, 403, 277, 75)).hit:
        tap(tasker, button(tasker, frame, "confirm", (276, 522, 188, 65)), stop_event)

    report("commission", "running", count, f"前往委托地图，准备{activity}。")
    frame = wait_for_map(tasker, stop_event, report, entering=True)
    gear_roi = (166, 612, 72, 117)
    gear = button(tasker, frame, "hunt_gear", gear_roi)
    tracking_roi = (gear.x - 51, gear.y - 4, 45, 39)
    button(tasker, frame, "tracking", tracking_roi)
    icon = frame[gear.y + 5:gear.y + 25, 22:42].copy()
    start_commission_auto(tasker, gear, gathering, stop_event)
    report("commission", "running", count, f"已开始游戏内托管，等待{activity}完成。")

    # 数量达标后从红色变成白色。只检查斜杠左侧，避免分母造成误判。
    done = JColorMatch(lower=[[210, 210, 210]], upper=[[255, 255, 255]],
                       roi=(gear.x - 112, gear.y + 5, 10, 17), count=10)
    deadline = monotonic() + 120
    finished_at = None
    interrupted = False
    observation = None
    while monotonic() < deadline:
        check_stop(stop_event, 0.15)
        frame = capture(tasker.controller)
        # 优先于进度判断。最后一次击杀也会刷出史莱姆，不能看到 4/4 就离开。
        slime = slime_target(tasker, frame)
        if slime:
            started = monotonic()
            frame = fight_slime(tasker, slime, stop_event, report)
            deadline += monotonic() - started
            finished_at = None
            interrupted = True
            observation = None
        if not recognize(tasker, frame, "tracking", tracking_roi).hit:
            finished_at = None
            observation = None
            continue
        if interrupted and not np.allclose(icon, frame[gear.y + 5:gear.y + 25, 22:42], atol=4):
            raise SystemExit("奇遇后委托追踪目标已改变，未恢复托管。")
        job = tasker.post_recognition("ColorMatch", done, frame).wait()
        if not job.succeeded:
            raise SystemExit(f"无法读取托管{activity}进度。")
        if job.get().nodes[0].recognition.hit:
            interrupted = False
            if finished_at is None:
                finished_at = monotonic()
            elif monotonic() - finished_at >= 3:
                break
            continue
        finished_at = None
        if not interrupted:
            continue

        if auto_running(frame, gear):
            interrupted = False
            report("commission", "running", count, f"原委托的{activity}托管仍在运行，继续等待完成。")
            continue
        # 只在奇遇后观察原委托。进度或体力变化说明托管已继续，不再点齿轮。
        digits = frame[gear.y + 5:gear.y + 22, gear.x - 112:gear.x - 102]
        red = (digits[:, :, 2] > 195) & (digits[:, :, 1] < 147) & (digits[:, :, 0] < 147)
        if np.count_nonzero(red) < 10:
            raise SystemExit("奇遇后无法确认委托剩余进度，未恢复托管。")
        # 只看体力个位附近的数字，避开左边会闪动的闪电。
        stamina = frame[32:48, 474:488, 1] > 170
        if observation is None:
            observation = monotonic(), red, stamina
            continue
        observed_at, before_red, before_stamina = observation
        if np.count_nonzero(red != before_red) >= 6 or np.count_nonzero(stamina != before_stamina) >= 10:
            interrupted = False
            report("commission", "running", count, f"奇遇后{activity}仍在进行，继续等待完成。")
        elif monotonic() - observed_at >= 3:
            if not on_map(tasker, frame):
                raise SystemExit("奇遇后未确认委托地图，未恢复托管。")
            current_gear = button(tasker, frame, "hunt_gear", gear_roi)
            start_commission_auto(tasker, current_gear, gathering, stop_event)
            interrupted = False
            report("commission", "running", count, f"奇遇结束，已恢复原委托的{activity}托管。")
    else:
        raise SystemExit(f"未确认{activity}完成，请检查体力、弹窗和游戏内托管状态。")

    report("commission", "running", count, f"{activity}已完成，返回委托页核对提交条件。")
    tap(tasker, button(tasker, frame, "back"), stop_event)
    frame = wait_for_map(tasker, stop_event, report, entering=False)
    frame = open_tasks(tasker, frame, stop_event)
    tap(tasker, button(tasker, frame, "tab_commission", TABS), stop_event)
    return read_page(tasker, "commission")


def scroll_list(tasker, page, frame, stop_event):
    # 上下两屏留出重叠，确保跨屏的委托卡片能完整出现。
    check_stop(stop_event)
    if not tasker.controller.post_swipe(267, 745, 267, 395, 950).wait().succeeded:
        raise SystemExit("滚动任务列表失败。")
    check_stop(stop_event, 1.8)
    after = read_page(tasker, page)
    # 实机滚动到底时抗锯齿仍有 1~3 级色差。
    if np.allclose(frame[120:862, 25:90], after[120:862, 25:90], atol=4):
        return None
    return after


def commissions(tasker, frame, report, stop_event, mode):
    count = 0
    awaiting_reward = False
    report("commission", "running", count, f"卷轴使用范围：{SCROLL_MODES[mode]}。")
    for _ in range(30):
        check_stop(stop_event)
        quota = free_quota(tasker, frame)
        paid = quota == 0
        if paid and mode == "free":
            report("commission", "running", count, "今日免费委托次数已用完。")
            break
        if paid and not has_scroll(tasker, frame):
            report("commission", "running", count, "委托卷轴已用完。")
            break

        box = submission(tasker, frame, paid, bounty_only=paid and mode == "bounty")
        if box is None and not awaiting_reward and mode != "free":
            target = commission_target(tasker, frame, bounty_only=mode == "bounty")
            if target:
                go, activity = target
                tap(tasker, go, stop_event)
                prompt = capture(tasker.controller)
                # 只有游戏明确提示自动合成时才一键提交。沿用下方的免费次数和卷轴核对。
                if activity == "采集" and recognize(tasker, prompt, "craft_prompt", (90, 371, 360, 83)).hit:
                    button(tasker, prompt, "gather_source", (70, 514, 176, 76))
                    box = button(tasker, prompt, "craft_submit", (247, 514, 217, 76))
                    report("commission", "running", count, "使用背包材料一键合成并提交。")
                else:
                    frame = map_commission(tasker, prompt, activity, report, count, stop_event)
                    awaiting_reward = True
                    continue
        if box is None:
            after = scroll_list(tasker, "commission", frame, stop_event)
            if after is None:
                if awaiting_reward:
                    raise SystemExit("托管结束后未找到可提交的委托，请检查游戏。")
                break
            frame = after
            continue

        tap(tasker, box, stop_event, delay=2.8)
        after = read_page(tasker, "commission")
        if paid:
            if np.allclose(frame[32:48, 481:519], after[32:48, 481:519], atol=4):
                raise SystemExit("卷轴库存未变化，停止提交。")
        elif free_quota(tasker, after) != quota - 1:
            raise SystemExit("委托额度未按预期减少，停止提交。")
        count += 1
        awaiting_reward = False
        cost = "消耗 1 张卷轴" if paid else "使用免费次数"
        report("commission", "running", count, f"委托已提交 {count} 项，本次{cost}。")
        frame = after
    else:
        raise SystemExit("委托页操作达到上限，未确认列表结束。")
    report("commission", "done", count, f"委托提交 {count} 项")
    return frame


def collect(tasker, page, frame, report, stop_event):
    count = 0
    # 动画可能让到底后的画面仍在变化，限制单页操作总数，避免无限滑动。
    for _ in range(30):
        check_stop(stop_event)
        # 成就卡片左右交错。“已达成”和“前往”都不是领取按钮。
        roi = (15, 80, 510, 787) if page == "achievement" else None
        box = recognize(tasker, frame, "claim", roi).box

        if box is None:
            after = scroll_list(tasker, page, frame, stop_event)
            if after is None:
                break
            frame = after
            continue

        # 领取后列表会重新排序，等奖励提示消失再重新取图。
        tap(tasker, box, stop_event, delay=2.8)
        after = read_page(tasker, page)
        if recognize(tasker, after, "claim", (box.x, box.y, box.w, box.h)).hit:
            # 日常、周常的下一条可领奖励会补到同一位置，需要确认任务标题已换。
            title = np.s_[box.y - 50:box.y - 23, 38:325]
            if page == "achievement" or np.allclose(frame[title], after[title], atol=4):
                raise SystemExit(f"未确认{PAGES[page]}奖励已领取，停止操作。")
        count += 1
        report(page, "running", count, f"{PAGES[page]}已领取 {count} 项。")
        frame = after
    else:
        raise SystemExit(f"{PAGES[page]}页操作达到上限，未确认列表结束。")
    check_stop(stop_event)
    report(page, "done", count, f"{PAGES[page]}领取 {count} 项")
    return frame


def run(tasker, pages, report, stop_event, scroll_mode="free"):
    """按游戏页签顺序处理所选任务，回报页签、状态、已确认数量和消息。"""
    if not pages or any(page not in PAGES for page in pages):
        raise ValueError("请选择有效的任务。")
    if scroll_mode not in SCROLL_MODES:
        raise ValueError("未知卷轴使用范围。")
    check_stop(stop_event)
    frame = capture(tasker.controller)
    slime = slime_target(tasker, frame)
    if slime:
        frame = fight_slime(tasker, slime, stop_event, report)
    # 任务菜单默认打开日常。即使未勾选日常，也要用这一帧定位其他页签。
    frame = open_tasks(tasker, frame, stop_event)
    for page in PAGES:
        if page not in pages:
            continue
        check_stop(stop_event)
        report(page, "running", 0, f"正在检查{PAGES[page]}任务。")
        if page != "daily":
            tap(tasker, button(tasker, frame, f"tab_{page}", TABS), stop_event)
            frame = read_page(tasker, page)
        if page == "commission":
            frame = commissions(tasker, frame, report, stop_event, scroll_mode)
        else:
            frame = collect(tasker, page, frame, report, stop_event)

    tap(tasker, button(tasker, frame, "back"), stop_event)
    frame = capture(tasker.controller)
    button(tasker, frame, "tasks")
    tap(tasker, button(tasker, frame, "back"), stop_event)
    if not recognize(tasker, capture(tasker.controller), "home").hit:
        raise SystemExit("奖励处理结束，未确认返回家园。")
    check_stop(stop_event)
    report(None, "done", 0, "已返回家园。")


def main():
    def report(page, status, count, message):
        if status == "done":
            print(message, flush=True)

    with single_input():
        run(connect(), list(PAGES), report, Event())


if __name__ == "__main__":
    main()
