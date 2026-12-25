"""ByteTrack 多目标跟踪服务。

基于 Ultralytics 官方 BYTETracker 实现（真实算法，非自写简化版）。
每个视频任务 / 摄像头会话创建独立 PersonTracker 实例，保证跟踪状态任务隔离。

统一输入：YOLO 检测结果（DetectionResult）
统一输出：TrackedDetection（track_id / class / confidence / bbox / tracking_state）
"""
from dataclasses import dataclass

import numpy as np
from ultralytics.engine.results import Boxes
from ultralytics.trackers import BYTETracker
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


class PersonTracker:
    """独立 ByteTrack 跟踪器实例（任务隔离）。"""

    def __init__(self, frame_rate: int = 30, params: dict | None = None) -> None:
        cfg = dict(YAML.load(check_yaml("bytetrack.yaml")))
        cfg.update(settings.tracker_params)  # 集中配置覆盖默认值
        if params:
            cfg.update(params)
        self._args = IterableSimpleNamespace(**cfg)
        self._frame_rate = frame_rate
        self._tracker = BYTETracker(self._args)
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
    ) -> list[TrackedDetection]:
        """将 YOLO 检测结果输入 ByteTrack，返回带 track_id 的跟踪结果。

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
