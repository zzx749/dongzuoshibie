from datetime import datetime

from pydantic import BaseModel, ConfigDict


class VideoSourceCreate(BaseModel):
    name: str
    source_type: str  # file | camera
    path: str | None = None
    device_index: int | None = None
    rtsp_url: str | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    duration: float | None = None
    file_size: int | None = None


class VideoSourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    source_type: str
    path: str | None = None
    device_index: int | None = None
    rtsp_url: str | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    duration: float | None = None
    file_size: int | None = None
    created_at: datetime
