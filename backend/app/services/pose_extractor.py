"""YOLOv8n-Pose 姿态关键点提取（裁剪式，V1）。

保留现有 YOLOv8n 检测 + ByteTrack；对指定 track 的 bbox 裁剪人体区域 → pose 推理
→ 按 IoU 匹配姿态框与指定 bbox → 关键点映射回原视频坐标。
裁剪区可能含其他人员：必须匹配，禁止直接取第一个人体结果。
"""
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch
from ultralytics import YOLO

from app.core.config import settings

# COCO 17 关键点骨架连线（用于前端绘制）
COCO_SKELETON = [
    (0, 1), (0, 2), (1, 3), (2, 4),  # 面部
    (5, 6), (5, 7), (7, 9), (6, 8), (8, 10),  # 手臂
    (5, 11), (6, 12),  # 躯干
    (11, 12), (11, 13), (13, 15), (12, 14), (14, 16),  # 腿
]


class PoseError(Exception):
    pass


@dataclass
class PoseResult:
    quality_status: str  # observed | low_confidence | missing | invalid
    reason: str | None
    keypoints: list | None  # 17×3 [x, y, conf]，原视频坐标
    valid_mask: list | None  # 17 个 0/1
    bbox: list | None  # 匹配到的人员框（原视频坐标）


def _iou_xyxy(a, b) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    iw, ih = max(0, ix2 - ix1), max(0, iy2 - iy1)
    inter = iw * ih
    area_a = max(0, a[2] - a[0]) * max(0, a[3] - a[1])
    area_b = max(0, b[2] - b[0]) * max(0, b[3] - b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def _center(b) -> tuple[float, float]:
    return ((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0)


def select_pose_candidate(target_bbox, pose_boxes, match_iou: float, center_dist_max: float, ambiguity_margin: float):
    """从姿态框列表中选出与指定 bbox 可靠匹配的候选。

    返回 (index | None, reason)。规则：
    - 无姿态框 → NO_POSE_DETECTED
    - 最高 IoU < match_iou → MATCH_FAILED
    - 最优候选中心相对偏离 > center_dist_max → CENTER_MISMATCH
    - 次优候选也达阈值且与最优 IoU 差 < ambiguity_margin → AMBIGUOUS_MATCH（歧义拒绝）
    """
    n = len(pose_boxes)
    if n == 0:
        return None, "NO_POSE_DETECTED"
    tw = max(1e-6, float(target_bbox[2] - target_bbox[0]))
    th = max(1e-6, float(target_bbox[3] - target_bbox[1]))
    tx, ty = _center(target_bbox)
    scored = []
    for i, b in enumerate(pose_boxes):
        iou = _iou_xyxy(b, target_bbox)
        px, py = _center(b)
        cdist_norm = ((px - tx) ** 2 + (py - ty) ** 2) ** 0.5 / max(tw, th)
        scored.append((iou, cdist_norm, i))
    scored.sort(key=lambda x: x[0], reverse=True)
    best_iou, best_cdist, best_idx = scored[0]
    if best_iou < match_iou:
        return None, "MATCH_FAILED"
    if best_cdist > center_dist_max:
        return None, "CENTER_MISMATCH"
    if n >= 2:
        second_iou = scored[1][0]
        if second_iou >= match_iou and (best_iou - second_iou) < ambiguity_margin:
            return None, "AMBIGUOUS_MATCH"
    return int(best_idx), None


def build_crop(bbox, frame_w: int, frame_h: int, expand: float, min_size: int) -> tuple | None:
    """由指定 bbox 生成裁剪区域（扩展边缘、clamp 到画面、最小尺寸校验）。"""
    x1, y1, x2, y2 = bbox
    w, h = x2 - x1, y2 - y1
    if w <= 0 or h <= 0:
        return None
    mx, my = w * expand, h * expand
    cx1 = max(0, int(x1 - mx))
    cy1 = max(0, int(y1 - my))
    cx2 = min(frame_w, int(x2 + mx))
    cy2 = min(frame_h, int(y2 + my))
    if cx2 - cx1 < min_size or cy2 - cy1 < min_size:
        return None
    return (cx1, cy1, cx2, cy2)


class PoseExtractor:
    """进程内单例姿态提取器（懒加载 yolov8n-pose）。"""

    def __init__(self) -> None:
        self._model: YOLO | None = None
        self._lock = threading.Lock()
        self._device: str | None = None
        self._gpu_name: str | None = None
        self._half = False
        self._load_error: str | None = None
        self._model_path: Path = settings.pose_model_path()

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    @property
    def device(self) -> str | None:
        return self._device

    def ensure_loaded(self) -> None:
        if self._model is not None:
            return
        with self._lock:
            if self._model is not None:
                return
            try:
                if not self._model_path.exists():
                    raise PoseError(f"姿态模型不存在: {self._model_path}（首次运行应自动下载 yolov8n-pose.pt）")
                model = YOLO(str(self._model_path))
                device = "cuda:0" if torch.cuda.is_available() else "cpu"
                model.to(device)
                self._device = device
                if device.startswith("cuda"):
                    self._gpu_name = torch.cuda.get_device_name(0)
                    model.half()
                    self._half = True
                # 预热
                model.predict(
                    source=np.zeros((160, 160, 3), np.uint8),
                    conf=settings.pose_conf_threshold,
                    imgsz=640,
                    device=device,
                    verbose=False,
                )
                self._model = model
            except PoseError:
                raise
            except Exception as exc:  # noqa: BLE001
                self._load_error = str(exc)
                raise PoseError(f"姿态模型加载失败: {exc}") from exc

    def extract_for_bbox(self, image, bbox: tuple | list) -> PoseResult:
        """对指定 bbox 进行裁剪 → pose → 匹配 → 关键点映射回原坐标。"""
        self.ensure_loaded()
        model = self._model
        frame_h, frame_w = image.shape[:2]
        crop = build_crop(bbox, frame_w, frame_h, settings.pose_crop_expand, settings.pose_min_box)
        if crop is None:
            return PoseResult("missing", "BOX_TOO_SMALL", None, None, None)
        x1, y1, x2, y2 = crop
        crop_img = image[y1:y2, x1:x2]

        try:
            res = model.predict(
                source=crop_img,
                conf=settings.pose_conf_threshold,
                imgsz=640,
                device=self._device,
                verbose=False,
            )[0]
        except Exception as exc:  # noqa: BLE001
            return PoseResult("invalid", f"POSE_INFERENCE_ERROR: {exc}", None, None, None)

        n = len(res.boxes) if res.boxes is not None else 0
        if n == 0:
            return PoseResult("missing", "NO_POSE_DETECTED", None, None, None)

        boxes = res.boxes.xyxy.cpu().numpy()
        kps = res.keypoints.data.cpu().numpy()  # (N,17,3) 裁剪图坐标

        # 目标 bbox 映射到裁剪图坐标并 clamp
        tb = np.array([bbox[0] - x1, bbox[1] - y1, bbox[2] - x1, bbox[3] - y1], dtype=float)
        tb = np.array([
            max(0.0, tb[0]), max(0.0, tb[1]),
            min(x2 - x1, tb[2]), min(y2 - y1, tb[3]),
        ])
        # 匹配：IoU + 中心距离 + 歧义拒绝（不取第一个检测结果）
        best_i, match_reason = select_pose_candidate(
            tb,
            boxes,
            settings.pose_match_iou,
            settings.pose_center_dist,
            settings.pose_ambiguity_margin,
        )
        if best_i is None:
            quality = "missing" if match_reason == "NO_POSE_DETECTED" else "low_quality"
            return PoseResult(quality, match_reason, None, None, None)

        kp = kps[best_i]  # (17,3) 裁剪图坐标
        valid = [int(kp[i, 2] >= settings.pose_keypoint_conf_thresh) for i in range(17)]
        n_valid = sum(valid)
        quality = "observed" if n_valid >= 8 else "low_confidence"
        reason = None if quality == "observed" else "LOW_KEYPOINT_COUNT"
        # 映射回原视频坐标并 clamp 到画面范围
        kp_orig = [
            [
                round(float(min(max(kp[i, 0] + x1, 0.0), frame_w - 1)), 3),
                round(float(min(max(kp[i, 1] + y1, 0.0), frame_h - 1)), 3),
                round(float(kp[i, 2]), 3),
            ]
            for i in range(17)
        ]
        bb = boxes[best_i]
        bbox_orig = [
            round(float(min(max(bb[0] + x1, 0.0), frame_w)), 3),
            round(float(min(max(bb[1] + y1, 0.0), frame_h)), 3),
            round(float(min(max(bb[2] + x1, 0.0), frame_w)), 3),
            round(float(min(max(bb[3] + y1, 0.0), frame_h)), 3),
        ]
        return PoseResult(quality, reason, kp_orig, valid, bbox_orig)

    def status(self) -> dict:
        return {
            "model_path": str(self._model_path),
            "model_exists": self._model_path.exists(),
            "loaded": self._model is not None,
            "device": self._device,
            "gpu_name": self._gpu_name,
            "half": self._half,
            "crop_expand": settings.pose_crop_expand,
            "min_box": settings.pose_min_box,
            "match_iou": settings.pose_match_iou,
            "keypoint_conf_thresh": settings.pose_keypoint_conf_thresh,
            "load_error": self._load_error,
        }


pose_extractor = PoseExtractor()
