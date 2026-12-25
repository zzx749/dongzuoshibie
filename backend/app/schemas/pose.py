from pydantic import BaseModel


class PoseOut(BaseModel):
    task_id: int
    care_order_id: int | None = None
    track_id: int
    person_id: int | None = None
    role: str | None = None
    frame_index: int
    timestamp: float
    bbox: list | None = None
    keypoints: list | None = None  # 17×3 [x, y, conf]
    keypoint_valid_mask: list | None = None  # 17×3 0/1
    quality_status: str
    reason: str | None = None
    coordinate_space: str | None = None
    model_version: str | None = None


class PoseFramePairOut(BaseModel):
    """单帧护工与老人的姿态记录。"""

    frame_index: int
    timestamp: float
    caregiver: PoseOut | None = None
    elder: PoseOut | None = None


class PoseListOut(BaseModel):
    total: int
    items: list[PoseOut] = []


class PoseAnalyzeOut(BaseModel):
    task_id: int
    care_order_id: int | None = None
    total_records: int
    observed: int
    low_confidence: int
    missing: int
    invalid: int
    message: str | None = None


class PoseConfigOut(BaseModel):
    model_name: str
    model_exists: bool
    loaded: bool
    device: str | None = None
    gpu_name: str | None = None
    half: bool
    crop_expand: float
    min_box: int
    match_iou: float
    keypoint_conf_thresh: float
    load_error: str | None = None
