"""每日食材采集，扫描伊格尼斯全图或历史采集区域。"""

import csv
import logging
import re
import time

from winrt.windows.globalization import Language
from winrt.windows.media.ocr import OcrEngine

import ignis_map
from check_mumu import capture, task_time
from claim_rewards import check_stop, fight_slime, on_map, slime_target, tap
from food_targets import FOODS, GEM, ICE_FRUIT, targets
from ignis_coords import position
from project_paths import LOGS
from weekly_mines import read_text


HISTORY = LOGS / "food.csv"
logger = logging.getLogger("assistant.food")


def _decode_history_line(raw, path):
    # 旧版可能在 GBK 表格末尾追加了 UTF-8 记录，需逐行解码。
    try:
        return raw.decode("utf-8-sig"), "utf-8-sig"
    except UnicodeDecodeError:
        try:
            return raw.decode("gbk"), "gbk"
        except UnicodeDecodeError as exc:
            raise ValueError(f"无法读取采集记录 {path}，请检查文件是否为 UTF-8 或 GBK 编码。") from exc


def _history_rows(path):
    if not path.exists():
        return
    with path.open("rb") as file:
        rows = csv.reader(_decode_history_line(line, path)[0] for line in file)
        next(rows, None)
        yield from rows


def last_time():
    latest = ""
    for row in _history_rows(HISTORY):
        if row:
            latest = row[0]
    return latest


def history_points():
    # 0、1 号共用已发现的位置。只读地图和人物坐标，掉落名称的识别误差不影响路线。
    points = set()
    for path in (LOGS / "food.csv", LOGS / "mumu-1" / "food.csv"):
        for row in _history_rows(path):
            if len(row) < 6 or row[1].strip() != "伊格尼斯":
                continue
            x, y = row[4].strip(), row[5].strip()
            if not (x.isdecimal() and y.isdecimal() and len(x) <= 3 and len(y) <= 3):
                continue
            x, y = int(x), int(y)
            if ignis_map.X_MIN <= x <= ignis_map.X_MAX and ignis_map.Y_MIN <= y <= ignis_map.Y_MAX:
                points.add((x, y))
    return points


def record(stamp, kind, reward, coords):
    HISTORY.parent.mkdir(exist_ok=True)
    # 追加时沿用中文表头的编码，新建或空文件仍写入 UTF-8 BOM。
    encoding = "utf-8-sig"
    if HISTORY.exists():
        with HISTORY.open("rb") as file:
            _, encoding = _decode_history_line(file.readline(), HISTORY)
    with HISTORY.open("a", encoding=encoding, newline="") as file:
        writer = csv.writer(file)
        if file.tell() == 0:
            writer.writerow(["采集时间", "地图", "食材外观", "掉落", "人物X", "人物Y"])
        writer.writerow([stamp, "伊格尼斯", kind, reward, *(coords or ("", ""))])


def result(engine, frame, kind):
    # 只读角色上方的奖励飘字，避免聊天、地名及体力数字干扰。
    text = read_text(engine, frame[223:360, 74:466, 1].copy())
    # 实机用“今天已经采集很多普通食材了，把它们留给更需要的人吧”提示限额。
    # OCR 可能漏掉首字或误读“普通”，结合采集类别和提示中的关键词判断。
    category = GEM if kind == GEM else "食材"
    if category in text and ("采集很多" in text or "留给更需要的人" in text):
        return "上限"
    if any(word in text for word in ("今日", "每日", "采集次数", "采集数量", category)) and any(
        word in text for word in ("上限", "已用完", "次数已满", "次数不足")
    ):
        return "上限"
    if "已被采集" in text or "已被其他" in text or "已消失" in text:
        return "失效"
    # 冰晶果的掉落名固定为采集目标，只需从奖励飘字确认数量。
    name_pattern = "" if kind == ICE_FRUIT else r"[一-龥]{2,9}"
    # 宝石按飘字记录实际掉落名和数量，不套用食材的 1、2、4 份限制。
    amount_pattern = r"[1-9]\d*|[lI]" if kind == GEM else r"[124lI]"
    drop = re.search(rf"({name_pattern})[xX×]({amount_pattern})(?!\d)", text)
    if drop:
        name = drop[1] or kind
        # 奖励飘字偶尔漏掉首字“多”，普通火龙果仍保留原名。
        if name == "汁火龙果":
            name = "多汁火龙果"
        amount = "1" if drop[2] in "lI" else drop[2]
        return f"{name} ×{amount}"
    return ""


def gather(tasker, engine, kind, box, stop, report, count):
    report("food", "running", count, f"发现{kind}，等待角色寻路和采集。")
    tap(tasker, box, stop, delay=0.15)
    deadline = task_time() + 30
    while task_time() < deadline:
        check_stop(stop, 0.12)
        frame = capture(tasker.controller)
        # 食材已经点过。遮挡期间只读上方短暂的掉落提示，不处理传送或奇遇。
        blocked = ignis_map.blocking_notice(tasker, frame)
        if not on_map(tasker, frame):
            if not blocked and ignis_map.dismiss_teleport(tasker, frame, stop) is not None:
                report("food", "running", count, "误点建筑，已取消传送，继续扫描食材。")
                return count, "传送"
            continue  # 跨区寻路时有短暂的黑屏和载入画面。
        slime = None if blocked else slime_target(tasker, frame)
        # 奇遇和落袋提示可能同时出现，保存触发帧的时间、坐标供战后核对。
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        if slime:
            fight_slime(tasker, slime, stop, report, wait_for_clear=ignis_map.wait_for_clear)
        reward = result(engine, frame, kind)
        if reward == "上限":
            report("food", "running", count, f"{kind}已达到采集上限，本次任务后续跳过这一类。")
            return count, "上限"
        if reward == "失效":
            report("food", "running", count, f"{kind}已被采走或消失。")
            return count, "失效"
        if reward:
            coords = position(frame)
            record(stamp, kind, reward, coords)
            place = f"({coords[0]},{coords[1]})" if coords else "（坐标被遮挡）"
            report("food", "collected", count + 1, f"{stamp} 伊格尼斯{place}，已采集{reward}。")
            return count + 1, "已采集"
        if slime:
            return count, "奇遇"
    report("food", "running", count, f"未确认{kind}采集结果，不计入次数。")
    return count, "未确认"


def run(tasker, report, stop, *, loops=1, optimize=False, scanned=0, skipped=0,
        first_loop=1, count=0, limited=(), prior_skipped=0):
    engine = OcrEngine.try_create_from_language(Language("zh-Hans"))
    if engine is None:
        raise SystemExit("请检查 Windows 中文 OCR，无法确认食材采集结果。")
    # 进入地图前确定路线，同一任务的各轮沿用本次启动时的坐标。
    atlas = ignis_map.atlas_image()
    if optimize:
        points = history_points()
        if not points:
            raise SystemExit("未找到可用的伊格尼斯采集坐标，请关闭“优化搜索”后先进行全图采集。")
        route = ignis_map.optimized_route(points)
        plan = f"伊格尼斯优化搜索，{len(points)} 个历史坐标合并为 {len(route)} 个视野。"
    else:
        route = ignis_map.scan_route(atlas)
        plan = f"伊格尼斯共 {len(route)} 个视野，按可通行区域逐行扫描。"
    report("food", "running", count, "正在进入伊格尼斯并定位扫描范围。")
    frame = ignis_map.enter(tasker, stop, report)
    report("food", "planned", len(route), plan)
    # 仅手动续扫同一任务时带入已确认的上限。正常启动始终从空集合开始。
    limited = set(limited)
    total_skipped = prior_skipped
    for current in range(first_loop, loops + 1):
        check_stop(stop)
        report("food", "loop", current, f"伊格尼斯开始第 {current}/{loops} 轮扫描。")
        # 续扫位置只用于首轮。后续各轮重新定位首个视野，沿用已确认的采集上限。
        if current > first_loop:
            scanned = skipped = 0
            frame = ignis_map.map_frame(tasker, stop)
        completed = scanned + skipped
        if completed:
            report("food", "scanned", scanned, "")
            report("food", "running", count, f"已扫描 {scanned} 个视野，跳过 {skipped} 个，从路线第 {completed+1} 处继续。")
        previous = None
        for index, point in enumerate(route[completed:], completed + 1):
            check_stop(stop)
            if not on_map(tasker, frame):
                raise SystemExit("未确认伊格尼斯地图，停止食材扫描。")
            slime = slime_target(tasker, frame)
            if slime:
                frame = fight_slime(tasker, slime, stop, report, wait_for_clear=ignis_map.wait_for_clear)
                previous = None
            # 每隔一段用总览重新校正一次，限制滑动惯性的累积偏差。
            if index % 8 == 0:
                previous = None
            frame = ignis_map.next_view(tasker, atlas, frame, previous, point, stop)
            previous = point
            while frame is not None:
                check_stop(stop)
                if not on_map(tasker, frame):
                    raise SystemExit("食材扫描途中离开地图，已停止。")
                slime = slime_target(tasker, frame)
                if slime:
                    frame = fight_slime(tasker, slime, stop, report, wait_for_clear=ignis_map.wait_for_clear)
                    frame = ignis_map.locate(tasker, atlas, frame, point, stop)
                    continue
                visible = [(k, b) for k, b in targets(tasker, frame) if k not in limited]
                if not visible:
                    break
                kind, box = visible[0]
                count, outcome = gather(tasker, engine, kind, box, stop, report, count)
                if outcome == "上限":
                    limited.add(kind)
                frame = ignis_map.map_frame(tasker, stop)
                previous = None
                if outcome in ("传送", "未确认") or (outcome != "奇遇" and len(visible) == 1):
                    break
                # 人物会传送，剩下的食材必须从原视野重新识别，不沿用旧坐标。
                frame = ignis_map.locate(tasker, atlas, frame, point, stop)
            if frame is None:
                skipped += 1
                previous = None
                report("food", "running", count, f"第 {index} 个视野无法确认位置，已跳过，下一处重新定位。")
                frame = ignis_map.map_frame(tasker, stop)
            if index % 50 == 0:
                logger.info("伊格尼斯第 %d/%d 轮扫描进度 %d/%d 采集=%d 遮挡=%d",
                            current, loops, index, len(route), count, skipped)
            report("food", "scanned", index - skipped, "")
            if len(limited) == len(FOODS):
                break
        total_skipped += skipped
        if len(limited) == len(FOODS):
            reason = f"所有采集物均已达到上限，第 {current}/{loops} 轮提前结束"
            break
    else:
        reason = f"已完成 {loops} 轮扫描"
    report("food", "done", count, f"伊格尼斯{reason}，累计采集 {count} 次，跳过 {total_skipped} 个遮挡视野。")
