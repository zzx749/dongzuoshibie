from pydantic import BaseModel


class QualityOut(BaseModel):
    task_id: int
    frame_index: int
    timestamp: float
    quality_score: float
    is_trusted: bool
    reasons: list[str] = []
    blur_score: float
    mean_brightness: float
    overexposed_ratio: float
    occlusion_ratio: float
    interpolated: bool
    interpolated_keypoints: dict | None = None
    algorithm_version: str | None = None


class QualityListOut(BaseModel):
    total: int
    items: list[QualityOut] = []


class QualitySummaryOut(BaseModel):
    task_id: int
    total_frames: int
    trusted_frames: int
    untrusted_frames: int
    interpolated_frames: int
    avg_quality_score: float
    reason_counts: dict[str, int] = {}
    message: str | None = None


class QualityConfigOut(BaseModel):
    blur_thresh: float
    overexpose_bright: int
    overexpose_ratio: float
    occlusion_ratio: float
    algorithm_version: str
