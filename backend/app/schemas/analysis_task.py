from datetime import datetime

from pydantic import BaseModel, ConfigDict


class TaskDetectIn(BaseModel):
    video_source_id: int
    care_order_id: int | None = None  # 可选：创建任务时关联照护工单


class AnalysisTaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    video_source_id: int | None = None
    status: str
    progress: float
    total_frames: int | None = None
    processed_frames: int = 0
    error_message: str | None = None
    device: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
