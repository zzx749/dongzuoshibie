"""多目标跟踪服务。

默认 BoT-SORT（交并比 + 外观特征匹配 + 卡尔曼运动）——外观特征为检测框裁剪的 HSV 颜色直方图
（L2 归一化），经 Ultralytics BOTSORT 的 ReID 接口（model="auto"）参与关联；
可配置 TRACKER_TYPE=bytetrack 回退到纯 ByteTrack（IoU+运动）。
每个视频任务 / 摄像头会话创建独立 PersonTracker 实例，保证跟踪状态任务隔离。

统一输入：YOLO 检测结果（DetectionResult）+ 可选当前帧图像（用于外观特征）
统一输出：TrackedDetection（track_id / class / confidence / bbox / tracking_state）
"""
from dataclasses import dataclass

import cv2
import numpy as np
from ultralytics.engine.results import Boxes
from ultralytics.trackers import BOTSORT, BYTETracker
from ultralytics.utils import IterableSimpleNamespace, YAML
from ultralytics.utils.checks import check_yaml

from app.core.config import settings
from app.services.detector import DetectionResult


@dataclass
class TrackedDetection:
    track_id: int | None
    class_id: int
    class_name: str
    confidence: float
    bbox: tuple[int, int, int, int]  # (x1, y1, x2, y2)
    tracking_state: str  # new | tracked | unmatched


def appearance_embedding(image, bbox, bins_h: int = 16, bins_s: int = 8) -> np.ndarray:
    """检测框裁剪的 HSV 颜色直方图（L2 归一化）作为外观特征向量。"""
    h, w = image.shape[:2]
    x1 = max(0, min(w - 1, int(bbox[0])))
    y1 = max(0, min(h - 1, int(bbox[1])))
    x2 = max(x1 + 1, min(w, int(bbox[2])))
    y2 = max(y1 + 1, min(h, int(bbox[3])))
    crop = image[y1:y2, x1:x2]
    if crop.size == 0:
        return np.zeros(bins_h * bins_s, dtype=np.float32)
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [bins_h, bins_s], [0, 180, 0, 256]).flatten()
    norm = float(np.linalg.norm(hist))
    if norm > 1e-12:
        hist = hist / norm
    return hist.astype(np.float32)


class PersonTracker:
    """独立跟踪器实例（任务隔离）：默认 BoT-SORT（IoU+外观），可配置 ByteTrack。"""

    def __init__(self, frame_rate: int = 30, params: dict | None = None) -> None:
        use_botsort = settings.tracker_type == "botsort"
        yaml_name = "botsort.yaml" if use_botsort else "bytetrack.yaml"
        cfg = dict(YAML.load(check_yaml(yaml_name)))
        cfg.update(settings.tracker_params)  # 集中配置覆盖默认值
        self._appearance = bool(use_botsort and settings.tracker_appearance)
        if use_botsort:
            cfg.update(
                {
                    "with_reid": self._appearance,
                    "model": "auto",  # 使用外部传入的外观特征
                    "proximity_thresh": settings.tracker_proximity_thresh,
                    "appearance_thresh": settings.tracker_appearance_thresh,
                    "gmc_method": "none",  # 本流水线不传入整帧用于 GMC
                }
            )
        if params:
            cfg.update(params)
        self._args = IterableSimpleNamespace(**cfg)
        self._frame_rate = frame_rate
        self._tracker = BOTSORT(self._args) if use_botsort else BYTETracker(self._args)
        self._seen_ids: set[int] = set()
        self._last_seen: dict[int, int] = {}  # track_id -> 最近可见帧号
        self._frame_index = -1
        self._current_results: list[TrackedDetection] = []

    # ------------------------------------------------------------------
    @property
    def seen_ids(self) -> set[int]:
        """会话内累计出现过的 track_id（不含 None）。"""
        return set(self._seen_ids)

    @property
    def current_ids(self) -> list[int]:
        """当前帧可见的 track_id。"""
        return sorted({r.track_id for r in self._current_results if r.track_id is not None})

    @property
    def lost_ids(self) -> list[int]:
        """当前处于 ByteTrack 缓冲期内（暂时丢失）的 track_id。"""
        buffer = int(getattr(self._args, "track_buffer", 30))
        return sorted(
            {
                tid
                for tid in self._seen_ids
                if tid not in self.current_ids
                and (self._frame_index - self._last_seen.get(tid, -(10**9))) <= buffer
            }
        )

    @property
    def current_results(self) -> list[TrackedDetection]:
        return list(self._current_results)

    # ------------------------------------------------------------------
    def update(
        self,
        result: DetectionResult,
        frame_index: int,
        timestamp: float,  # noqa: ARG001  时间戳由调用方使用，此处仅推进跟踪状态
        image=None,  # 可选当前帧图像（用于外观特征）
    ) -> list[TrackedDetection]:
        """将 YOLO 检测结果输入跟踪器，返回带 track_id 的跟踪结果。

        返回结果与输入检测一一对应（unmatched 的检测 track_id 为 None）。
        """
        self._frame_index = frame_index
        h = result.image_height
        w = result.image_width
        dets = result.detections

        if dets:
            data = np.array(
                [[d.bbox[0], d.bbox[1], d.bbox[2], d.bbox[3], d.confidence, d.class_id] for d in dets],
                dtype=np.float32,
            )
        else:
            data = np.empty((0, 6), dtype=np.float32)  # 无人员也推进跟踪器帧状态
        boxes = Boxes(data, orig_shape=(h, w))
        if self._appearance and image is not None and dets:
            feats = np.stack([appearance_embedding(image, d.bbox) for d in dets]).astype(np.float32)
            out = self._tracker.update(boxes, feats=feats)
        else:
            out = self._tracker.update(boxes)

        # out 每行: [x1, y1, x2, y2, track_id, score, cls, idx]，idx 为输入检测下标
        assigned: dict[int, TrackedDetection] = {}
        for row in out:
            idx = int(row[7])
            track_id = int(row[4])
            x1, y1, x2, y2 = (int(round(v)) for v in row[:4])
            state = "new" if track_id not in self._seen_ids else "tracked"
            assigned[idx] = TrackedDetection(
                track_id=track_id,
                class_id=int(row[6]),
                class_name="person",
                confidence=float(row[5]),
                bbox=(x1, y1, x2, y2),
                tracking_state=state,
            )
            self._seen_ids.add(track_id)
            self._last_seen[track_id] = frame_index

        results: list[TrackedDetection] = []
        for i, det in enumerate(dets):
            if i in assigned:
                results.append(assigned[i])
            else:
                # 检测到但未成功关联跟踪 ID
                results.append(
                    TrackedDetection(
                        track_id=None,
                        class_id=det.class_id,
                        class_name=det.class_name,
                        confidence=det.confidence,
                        bbox=det.bbox,
                        tracking_state="unmatched",
                    )
                )
        self._current_results = results
        return results

    def reset(self) -> None:
        """重置跟踪器（重新分配 ID 从 1 开始）。"""
        self._tracker = BYTETracker(self._args)
        self._seen_ids = set()
        self._last_seen = {}
        self._frame_index = -1
        self._current_results = []
