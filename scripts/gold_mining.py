"""通过罗拉来源采集金矿，一轮只使用开始时的可用体力。"""

import re
from time import monotonic

import numpy as np
from winrt.windows.globalization import Language
from winrt.windows.media.ocr import OcrEngine

from check_mumu import capture, recognize
from claim_rewards import auto_running, button, check_stop, fight_slime, on_map, slime_target, tap, wait_for_map
from weekly_mines import CHANNELS, in_channel, mine_message, ore_target, read_text


COST = 5


def stamina(engine, frame):
    # 地图上只取白色分子，过滤灰色的体力上限。这个读数只用于观察进度。
    # 数字剩一位时闪电图标会向右移，需要避开它并保留斜杠后的数字辅助 OCR。
    icon = frame[32:46, 470:474].astype(int)
    single = np.any((icon[:, :, 2] - icon[:, :, 0] > 95) & (icon[:, :, 2] > 209))
    digits = frame[30:51, 478:526, 1] if single else frame[30:51, 457:529, 1]
    gray = np.where(digits > (138 if single else 170), 0, 255).astype(np.uint8)
    gray = np.pad(gray, 3, constant_values=255)
    text = read_text(engine, gray.repeat(3, 0).repeat(4 if single else 3, 1)).replace("／", "/")
    match = re.fullmatch(r"([0-9])/300" if single else r"([0-9]{1,3})/[0-9]{0,3}", text)
    return int(match[1]) if match else None


def selection(engine, frame):
    # 核对游戏显示的“预计体力消耗”和“采集次数”，不根据滑块位置猜次数。
    gray = np.where(frame[444:470, 320:454, 2] < 100, 0, 255).astype(np.uint8)
    energy = read_text(engine, gray.repeat(2, 0).repeat(2, 1)).replace("／", "/")
    gray = frame[528:556, 76:222, 1]
    count = read_text(engine, gray.repeat(3, 0).repeat(3, 1)).replace("／", "/")
    e = re.fullmatch(r"(\d{1,4})/(\d{1,4})", energy)
    n = re.search(r"(\d{1,3})/(\d{1,3})$", count)
    if not e or not n:
        raise SystemExit(f"未读清金矿托管次数或体力（{count}，{energy}），未启动托管。")
    cost, available = map(int, e.groups())
    chosen, maximum = map(int, n.groups())
    if not (0 < chosen <= maximum <= available // COST and chosen * COST == cost):
        raise SystemExit(f"金矿托管次数与体力不符（{count}，{energy}），未启动托管。")
    return chosen, maximum, available


def gold_gear(tasker, frame):
    if not on_map(tasker, frame):
        return None
    coin = recognize(tasker, frame, "gold_track", (0, 608, 65, 128), threshold=0.78).box
    if coin:
        # 转动中的黄色弧线会降低与静态齿轮的匹配分数。
        return recognize(tasker, frame, "hunt_gear", (164, coin.y - 13, 80, 55), threshold=0.72).box
    return None


def enter_map(tasker, stop_event, report):
    frame = capture(tasker.controller)
    if any(in_channel(tasker, frame, c) for c in CHANNELS):
        tap(tasker, button(tasker, frame, "chat_close", (0, 885, 62, 71)), stop_event)
        frame = capture(tasker.controller)
    if on_map(tasker, frame):
        slime = slime_target(tasker, frame)
        if slime:
            frame = fight_slime(tasker, slime, stop_event, report)
        if gold_gear(tasker, frame):
            return frame
        tap(tasker, button(tasker, frame, "back"), stop_event)
        frame = wait_for_map(tasker, stop_event, report, entering=False)

    button(tasker, frame, "home")
    # 货币栏随余额和体力位数横向移动。先找罗拉，再限定为它右侧的第一个加号。
    coin = recognize(tasker, frame, "gold_home", (170, 15, 158, 55), threshold=0.80).box
    if not coin:
        raise SystemExit("家园未识别到罗拉图标，未打开货币窗口。")
    tap(tasker, button(tasker, frame, "gold_plus", (coin.x + 36, 18, 75, 47)), stop_event)
    frame = capture(tasker.controller)
    # “购买罗拉”页只点击上方物品图标，绝不点击下方购买按钮。
    button(tasker, frame, "gold_shop", (172, 235, 198, 71))
    tap(tasker, button(tasker, frame, "gold_icon", (190, 310, 153, 108)), stop_event)
    frame = capture(tasker.controller)
    tap(tasker, button(tasker, frame, "gold_source", (71, 478, 380, 238)), stop_event)
    frame = capture(tasker.controller)
    if recognize(tasker, frame, "gold_enter", (89, 395, 361, 80)).hit:
        tap(tasker, button(tasker, frame, "confirm", (276, 522, 188, 65)), stop_event)

    # 金矿追踪条的位置随当前主线任务移动。
    deadline = monotonic() + 20
    while monotonic() < deadline:
        check_stop(stop_event, 0.2)
        frame = capture(tasker.controller)
        if gold_gear(tasker, frame):
            return frame
    raise SystemExit("未确认伊格尼斯金矿追踪栏，未启动托管。")


def start_batch(tasker, engine, frame, stop_event, remaining=None):
    gear = gold_gear(tasker, frame)
    if not gear:
        raise SystemExit("未确认原金矿追踪栏，不启动托管。")
    if auto_running(frame, gear):
        raise SystemExit("金矿托管已在运行，未重复启动。")
    tap(tasker, gear, stop_event, delay=0.8)
    frame = capture(tasker.controller)
    button(tasker, frame, "auto_title", (172, 200, 194, 181))
    button(tasker, frame, "gold_auto", (214, 291, 110, 114))
    tap(tasker, button(tasker, frame, "gold_max", (413, 546, 61, 56)), stop_event, delay=0.5)
    frame = capture(tasker.controller)
    chosen, maximum, available = selection(engine, frame)
    if chosen != maximum:
        raise SystemExit("金矿采集次数没有选到最大值，未启动托管。")
    # 战斗期间可能自然恢复体力，不能把新得到的次数追加到本轮。
    if remaining is not None and chosen > remaining:
        minus = button(tasker, frame, "gold_minus", (65, 543, 62, 66))
        for _ in range(chosen - remaining):
            tap(tasker, minus, stop_event, delay=0.15)
        frame = capture(tasker.controller)
        chosen, _, available = selection(engine, frame)
        if chosen != remaining:
            raise SystemExit("无法确认剩余金矿采集次数，未继续托管。")
    button(tasker, frame, "gold_auto", (214, 291, 110, 114))
    tap(tasker, button(tasker, frame, "auto_start", (143, 592, 244, 113)), stop_event, delay=0.15)
    return chosen, available


def collect_bonus(tasker, engine, frame, report, stop_event, done):
    """托管结束或被奇遇打断后，采同屏尚未采过的大金矿。"""
    previous = None
    while on_map(tasker, frame):
        check_stop(stop_event)
        slime = slime_target(tasker, frame)
        if slime:
            frame = fight_slime(tasker, slime, stop_event, report)
            continue
        target = ore_target(tasker, frame, full_gold=True)
        if not target:
            break
        # 飘字可能来自上一笔奖励，原位置仍是满格时不重复点击。
        if previous and abs(previous.x - target.x) < target.w and abs(previous.y - target.y) < target.h:
            report("gold", "running", done, "大金矿次数条未变化，停止本次额外采集。")
            break
        tap(tasker, target, stop_event, delay=0.15)
        deadline = monotonic() + 15
        while monotonic() < deadline:
            check_stop(stop_event, 0.15)
            frame = capture(tasker.controller)
            slime = slime_target(tasker, frame)
            if slime:
                frame = fight_slime(tasker, slime, stop_event, report)
                break
            result = mine_message(engine, frame, clicked=True)
            if result:
                report("gold", "running", done, f"大金矿：{result}。")
                if result == "已达每周采集上限":
                    return frame
                previous = target
                check_stop(stop_event, 1)
                frame = capture(tasker.controller)
                break
        else:
            report("gold", "running", done, "大金矿采集未确认，停止本次额外采集。")
            break
    return frame


def run(tasker, report, stop_event):
    engine = OcrEngine.try_create_from_language(Language("zh-Hans"))
    if engine is None:
        raise SystemExit("无法读取体力，请检查 Windows 中文 OCR。")
    report("gold", "running", 0, "正在通过罗拉来源定位金矿。")
    frame = enter_map(tasker, stop_event, report)
    slime = slime_target(tasker, frame)
    if slime:
        frame = fight_slime(tasker, slime, stop_event, report)
    current = stamina(engine, frame)
    if current is not None and current < COST:
        report("gold", "done", 0, "剩余体力不足 5 点，不启动金矿托管。")
        return
    total, batch_stamina = start_batch(tasker, engine, frame, stop_event)
    report("gold", "planned", total, f"开始采集金矿，本轮最多 {total} 次。")
    done = batch_start = 0
    interrupted = False
    observed_at = None
    changed = monotonic()
    while True:
        check_stop(stop_event, 0.15)
        frame = capture(tasker.controller)
        slime = slime_target(tasker, frame)
        if slime:
            frame = fight_slime(tasker, slime, stop_event, report)
            interrupted = True
            observed_at = None
            changed = monotonic()
        if monotonic() - changed > 45:
            raise SystemExit("未确认金矿采集进度，请检查地图和托管状态。")
        gear = gold_gear(tasker, frame)
        if not gear:
            observed_at = None
            continue
        if interrupted and auto_running(frame, gear):
            interrupted = False
            report("gold", "running", done, "金矿追踪齿轮仍在转动，继续等待采集。")
        current = stamina(engine, frame)
        if current is None or current > batch_stamina + COST:
            observed_at = None
            continue
        # 体力按 5 点扣除，期间自然恢复一两点仍算一次完整采集。
        progress = min(total, batch_start + (batch_stamina - current + COST - 1) // COST)
        if progress > done:
            if interrupted and observed_at is not None:
                interrupted = False
                report("gold", "running", done, "奇遇后金矿托管仍在进行，继续等待采集。")
            done = progress
            changed = monotonic()
            observed_at = None
            report("gold", "running", done, f"普通金矿进度 {done}/{total}，剩余体力 {current}。")
        if progress < done or (done < total and not interrupted):
            observed_at = None
            continue
        # 等战后第一帧可读的追踪栏出现，再观察 3 秒，避免游戏已自行继续时重开托管。
        if observed_at is None:
            observed_at = monotonic()
        if monotonic() - observed_at < 3:
            continue
        frame = collect_bonus(tasker, engine, frame, report, stop_event, done)
        if done >= total or current < COST:
            report("gold", "done", done, f"本轮普通金矿采集完成，共 {done} 次。")
            return
        check_stop(stop_event)
        # 用新托管框确认的体力计算这一段，战斗、捡大矿期间回复的体力不影响原次数上限。
        amount, batch_stamina = start_batch(tasker, engine, frame, stop_event, total - done)
        batch_start = done
        report("gold", "running", done, f"奇遇结束，恢复金矿托管，继续采集 {amount} 次。")
        interrupted = False
        observed_at = None
        changed = monotonic()
