from pydantic import BaseModel


class InteractionOut(BaseModel):
    task_id: int
    care_order_id: int | None = None
    frame_index: int
    timestamp: float
    caregiver_track_id: int | None = None
    elder_track_id: int | None = None
    caregiver_person_id: int | None = None
    elder_person_id: int | None = None
    state: str
    raw_state: str | None = None
    distance_center: float | None = None
    distance_normalized: float | None = None
    distance_bbox: float | None = None
    iou: float | None = None
    relative_direction: str | None = None
    confidence: float
    is_observed: bool
    quality_status: str
    reason: str | None = None
    algorithm_version: str | None = None


class InteractionListOut(BaseModel):
    total: int
    items: list[InteractionOut]


class StateStatOut(BaseModel):
    state: str
    frames: int
    duration: float


class InteractionSummaryOut(BaseModel):
    task_id: int
    care_order_id: int | None = None
    total_frames: int
    valid_observed_frames: int
    analyzable_frames: int
    state_change_count: int
    states: list[StateStatOut] = []
    reason_counts: dict[str, int] = {}
    message: str | None = None


class InteractionConfigOut(BaseModel):
    algorithm_version: str
    params: dict[str, float | int]
