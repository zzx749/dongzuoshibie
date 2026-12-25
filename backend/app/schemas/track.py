from pydantic import BaseModel


class TrackStatsOut(BaseModel):
    """某个 track_id 的任务内统计。"""

    track_id: int
    first_frame: int
    last_frame: int
    frame_count: int
    max_confidence: float
    first_timestamp: float | None = None
    last_timestamp: float | None = None


class TrajectoryPointOut(BaseModel):
    """某个 track_id 的单帧轨迹点。"""

    frame_index: int
    timestamp: float
    confidence: float
    bbox: list[int]  # [x1, y1, x2, y2]


class FrameTrackOut(BaseModel):
    """某帧内可见的跟踪目标。"""

    track_id: int
    class_name: str
    confidence: float
    bbox: list[int]
