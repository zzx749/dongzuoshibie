from datetime import datetime

from sqlalchemy import DateTime, Float, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class VideoSource(Base):
    """视频源：本地文件或摄像头。"""

    __tablename__ = "video_source"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    source_type: Mapped[str] = mapped_column(String(16), nullable=False)  # file | camera
    path: Mapped[str | None] = mapped_column(String(512))
    device_index: Mapped[int | None] = mapped_column(Integer)
    rtsp_url: Mapped[str | None] = mapped_column(String(512))
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    fps: Mapped[float | None] = mapped_column(Float)
    duration: Mapped[float | None] = mapped_column(Float)  # 秒
    file_size: Mapped[int | None] = mapped_column(Integer)  # 字节
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
