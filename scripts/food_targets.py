"""伊格尼斯地图上的食材和宝石。"""

from maa.define import Rect
from maa.pipeline import JTemplateMatch


ICE_FRUIT = "冰晶果"
GEM = "宝石"

# 纯绿色区域不参与匹配，避开地面、光圈及粒子动画。
FOODS = (
    ("冰冻海虾", "food_ice.png", 0.81),
    ("火龙果", "food_red.png", 0.66),
    (ICE_FRUIT, "food_blue.png", 0.60),
    # 保留彩色晶体和石座内部，排除右下角的闪光。
    (GEM, "food_gem.png", 0.72),
)


def targets(tasker, frame):
    found = []
    for kind, template, threshold in FOODS:
        params = JTemplateMatch(
            template=[template], roi=(0, 68, 540, 678), green_mask=True,
            threshold=[threshold], order_by="Score",
        )
        job = tasker.post_recognition("TemplateMatch", params, frame).wait()
        if not job.succeeded:
            raise SystemExit(f"识别伊格尼斯食材「{kind}」失败。")
        for match in job.get().nodes[0].recognition.filtered_results:
            box = Rect(*match.box)
            x, y = box.x + box.w // 2, box.y + box.h // 2
            # 匹配区域给模板边缘留出空间，最终点击只落在可操作的地图上。
            if not (20 <= x <= 520 and 86 <= y <= 730):
                continue
            if (x < 74 and y < 150) or (x > 378 and y < 225) or (x < 220 and y > 645):
                continue
            found.append((kind, box))
    return found
