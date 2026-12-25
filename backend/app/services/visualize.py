"""检测/跟踪结果可视化：按 track_id 分配不同颜色绘制检测框与标签。"""
from typing import Any

import cv2

# BGR 调色板，按 track_id 取色；同一人员跨帧保持同色
_PALETTE = [
    (0, 0, 255),    # 红
    (0, 200, 0),    # 绿
    (255, 0, 0),    # 蓝
    (0, 255, 255),  # 黄
    (255, 0, 255),  # 品红
    (255, 255, 0),  # 青
    (128, 0, 128),  # 紫
    (0, 128, 255),  # 橙
    (255, 128, 0),  # 天蓝
    (0, 255, 128),  # 亮绿
]

_UNMATCHED_COLOR = (0, 200, 0)


def _color_for(track_id: int | None) -> tuple[int, int, int]:
    if track_id is None:
        return _UNMATCHED_COLOR
    return _PALETTE[track_id % len(_PALETTE)]


def draw_detections(image, items: list[Any]) -> Any:
    """在图像拷贝上绘制每个目标（支持 TrackedDetection 或 Detection）的框与标签。"""
    img = image.copy()
    for it in items:
        x1, y1, x2, y2 = it.bbox
        color = _color_for(getattr(it, "track_id", None))
        cv2.rectangle(img, (x1, y1), (x2, y2), color, 2)
        if getattr(it, "track_id", None) is not None:
            label = f"ID{it.track_id} {it.class_name} {it.confidence:.2f}"
        else:
            label = f"{it.class_name} {it.confidence:.2f}"
        cv2.putText(
            img,
            label,
            (x1, max(y1 - 8, 16)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            color,
            2,
            cv2.LINE_AA,
        )
    return img
