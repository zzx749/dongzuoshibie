"""护工与老人交互状态判定的纯几何计算（轻量 CPU，无模型依赖）。

所有距离阈值均使用按画面宽高归一化的值，避免不同分辨率阈值不一致。
"""
import math

from app.constants import (
    DIRECTION_ABOVE,
    DIRECTION_BELOW,
    DIRECTION_LEFT,
    DIRECTION_OVERLAP,
    DIRECTION_RIGHT,
)

# 中心点归一化位移小于该值时视为「中心区域重叠」
_CENTER_REGION_EPS = 0.03


def is_valid_bbox(bbox: tuple | list, width: int, height: int) -> bool:
    """目标框合法性：x1<x2、y1<y2、面积>0 且在画面范围内。"""
    x1, y1, x2, y2 = bbox
    if x2 - x1 <= 0 or y2 - y1 <= 0:
        return False
    if x1 < 0 or y1 < 0 or x2 > width or y2 > height:
        return False
    return True


def center(bbox) -> tuple[float, float]:
    x1, y1, x2, y2 = bbox
    return (x1 + x2) / 2.0, (y1 + y2) / 2.0


def center_distance(bbox_a, bbox_b) -> float:
    """两个目标框中心点欧氏距离（像素）。"""
    (ax, ay), (bx, by) = center(bbox_a), center(bbox_b)
    return math.hypot(ax - bx, ay - by)


def normalized_center_distance(bbox_a, bbox_b, width: int, height: int) -> float:
    """按画面宽高归一化的中心距离：sqrt((dx/w)² + (dy/h)²)。"""
    (ax, ay), (bx, by) = center(bbox_a), center(bbox_b)
    dx = (ax - bx) / width
    dy = (ay - by) / height
    return math.sqrt(dx * dx + dy * dy)


def bbox_distance(bbox_a, bbox_b) -> float:
    """两个目标框边界之间的最短距离（像素）；重叠或相交时为 0。"""
    gx = max(0.0, max(bbox_a[0], bbox_b[0]) - min(bbox_a[2], bbox_b[2]))
    gy = max(0.0, max(bbox_a[1], bbox_b[1]) - min(bbox_a[3], bbox_b[3]))
    return math.hypot(gx, gy)


def _area(bbox) -> float:
    return max(0.0, bbox[2] - bbox[0]) * max(0.0, bbox[3] - bbox[1])


def iou(bbox_a, bbox_b) -> float:
    """两个目标框的交并比；不重叠=0，非法或零面积框返回 0。"""
    if _area(bbox_a) <= 0 or _area(bbox_b) <= 0:
        return 0.0
    ix1 = max(bbox_a[0], bbox_b[0])
    iy1 = max(bbox_a[1], bbox_b[1])
    ix2 = min(bbox_a[2], bbox_b[2])
    iy2 = min(bbox_a[3], bbox_b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    union = _area(bbox_a) + _area(bbox_b) - inter
    if union <= 0:
        return 0.0
    return inter / union


def relative_direction(bbox_a, bbox_b, width: int, height: int) -> str:
    """a（护工）相对 b（老人）的方向，按画面宽高归一化避免宽高比误判。"""
    (ax, ay), (bx, by) = center(bbox_a), center(bbox_b)
    dx = (ax - bx) / width
    dy = (ay - by) / height
    if abs(dx) < _CENTER_REGION_EPS and abs(dy) < _CENTER_REGION_EPS:
        return DIRECTION_OVERLAP
    if abs(dx) >= abs(dy):
        return DIRECTION_RIGHT if dx > 0 else DIRECTION_LEFT
    return DIRECTION_BELOW if dy > 0 else DIRECTION_ABOVE


def compute_pair_metrics(bbox_a, bbox_b, width: int, height: int) -> dict:
    """一次性计算两人之间的全部几何指标。"""
    return {
        "distance_center": round(center_distance(bbox_a, bbox_b), 3),
        "distance_normalized": round(normalized_center_distance(bbox_a, bbox_b, width, height), 4),
        "distance_bbox": round(bbox_distance(bbox_a, bbox_b), 3),
        "iou": round(iou(bbox_a, bbox_b), 4),
        "relative_direction": relative_direction(bbox_a, bbox_b, width, height),
    }
