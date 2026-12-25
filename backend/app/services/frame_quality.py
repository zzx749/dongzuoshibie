"""低质帧处理：遮挡面积>50% / 模糊 / 过曝 判定 → 不可信标记 → 质量分值 → 相邻帧插值补全。

- 模糊：灰度图 Laplacian 方差 < frame_blur_thresh
- 过曝：灰度 >= frame_overexpose_bright 的像素占比 > frame_overexpose_ratio
- 遮挡：目标框被其他检测框覆盖的面积占比 > frame_occlusion_ratio（优先绑定目标，否则全部检测框）
- quality_score: 0-100（违规越重分越低），is_trusted = 无任何违规
"""
from dataclasses import dataclass

import cv2
import numpy as np

from app.core.config import settings


@dataclass
class FrameQualityResult:
    quality_score: float
    is_trusted: bool
    reasons: list[str]
    blur_score: float
    mean_brightness: float
    overexposed_ratio: float
    occlusion_ratio: float


def _clamp01(v: float) -> float:
    return max(0.0, min(1.0, float(v)))


def bbox_area(b) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def occlusion_ratio(target, others, grid: int = 64) -> float:
    """目标框被其他框覆盖的面积占比（网格近似并集，裁剪到目标框内）。"""
    x1, y1, x2, y2 = target
    w, h = x2 - x1, y2 - y1
    if w <= 0 or h <= 0:
        return 0.0
    cov = np.zeros((grid, grid), dtype=bool)
    for o in others:
        ox1, oy1 = max(x1, o[0]), max(y1, o[1])
        ox2, oy2 = min(x2, o[2]), min(y2, o[3])
        if ox2 <= ox1 or oy2 <= oy1:
            continue
        gx1 = int((ox1 - x1) / w * grid)
        gx2 = int(np.ceil((ox2 - x1) / w * grid))
        gy1 = int((oy1 - y1) / h * grid)
        gy2 = int(np.ceil((oy2 - y1) / h * grid))
        cov[max(0, gy1):min(grid, gy2), max(0, gx1):min(grid, gx2)] = True
    return float(cov.mean())


def assess_frame(image, boxes: list, bound_boxes: list | None = None) -> FrameQualityResult:
    """评估一帧的质量（图像 + 该帧检测框 + 可选绑定目标框）。"""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    blur_score = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    over_ratio = float((gray >= settings.frame_overexpose_bright).mean())
    mean_bright = float(gray.mean())

    targets = bound_boxes if bound_boxes else boxes
    occ = 0.0
    for t in targets:
        others = [b for b in boxes if b != t]
        occ = max(occ, occlusion_ratio(t, others))

    b_blur = _clamp01((settings.frame_blur_thresh - blur_score) / max(1e-6, settings.frame_blur_thresh))
    b_over = _clamp01(
        (over_ratio - settings.frame_overexpose_ratio) / max(1e-6, 1.0 - settings.frame_overexpose_ratio)
    )
    b_occ = _clamp01(
        (occ - settings.frame_occlusion_ratio) / max(1e-6, 1.0 - settings.frame_occlusion_ratio)
    )
    reasons: list[str] = []
    if b_blur > 0:
        reasons.append("BLUR")
    if b_over > 0:
        reasons.append("OVEREXPOSED")
    if b_occ > 0:
        reasons.append("OCCLUDED")
    score = round(100.0 * (1.0 - 0.3 * b_blur - 0.3 * b_over - 0.4 * b_occ), 2)
    score = max(0.0, min(100.0, score))
    return FrameQualityResult(
        quality_score=score,
        is_trusted=len(reasons) == 0,
        reasons=reasons,
        blur_score=round(blur_score, 2),
        mean_brightness=round(mean_bright, 2),
        overexposed_ratio=round(over_ratio, 4),
        occlusion_ratio=round(occ, 4),
    )


def interpolate_untrusted(db, task_id: int) -> int:
    """对不可信帧用相邻可信帧的已观测姿态关键点做线性插值补全。

    结果写入 FrameQuality.interpolated / interpolated_keypoints（不修改 pose_frame 原始记录）。
    返回成功插值的不可信帧数。
    """
    from app.models import FrameQuality, PoseFrame

    fqs = (
        db.query(FrameQuality)
        .filter(FrameQuality.task_id == task_id)
        .order_by(FrameQuality.frame_index)
        .all()
    )
    poses = db.query(PoseFrame).filter(PoseFrame.task_id == task_id).all()
    pose_map: dict[str, dict[int, list]] = {}
    for r in poses:
        if r.role in ("CAREGIVER", "ELDER") and r.keypoints and r.quality_status in ("observed", "low_confidence"):
            pose_map.setdefault(r.role, {})[r.frame_index] = r.keypoints

    count = 0
    for fq in fqs:
        if fq.is_trusted:
            fq.interpolated = False
            fq.interpolated_keypoints = None
            continue
        interp: dict[str, list] = {}
        for role in ("CAREGIVER", "ELDER"):
            pm = pose_map.get(role, {})
            prev_f = max((fi for fi in pm if fi < fq.frame_index), default=None)
            next_f = min((fi for fi in pm if fi > fq.frame_index), default=None)
            if prev_f is None or next_f is None:
                continue
            a, b = pm[prev_f], pm[next_f]
            t = (fq.frame_index - prev_f) / (next_f - prev_f)
            interp[role] = [
                [
                    round(a[i][0] + (b[i][0] - a[i][0]) * t, 3),
                    round(a[i][1] + (b[i][1] - a[i][1]) * t, 3),
                    round(min(a[i][2], b[i][2]), 3),
                ]
                for i in range(17)
            ]
        fq.interpolated = bool(interp)
        fq.interpolated_keypoints = interp if interp else None
        if interp:
            count += 1
    return count
