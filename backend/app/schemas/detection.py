from pydantic import BaseModel


class DetectionOut(BaseModel):
    class_id: int
    class_name: str
    confidence: float
    bbox: list[int]  # [x1, y1, x2, y2]
    track_id: int | None = None


class DetectionFrameOut(BaseModel):
    task_id: int
    frame_index: int
    timestamp: float
    person_count: int
    track_count: int = 0
    inference_ms: float
    device: str | None = None
    detections: list[DetectionOut] = []
