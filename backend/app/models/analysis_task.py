from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class AnalysisTask(Base):
    """视频分析任务（后台执行）。"""

    __tablename__ = "analysis_task"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    video_source_id: Mapped[int | None] = mapped_column(
        ForeignKey("video_source.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String(16), default="pending")
    # pending | running | success | failed | stopped
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    total_frames: Mapped[int | None] = mapped_column(Integer)
    processed_frames: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(String(512))
    device: Mapped[str | None] = mapped_column(String(32))  # 推理设备（cuda:0 / cpu）
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)

    video_source = relationship("VideoSource")
