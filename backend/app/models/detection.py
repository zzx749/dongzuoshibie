from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Detection(Base):
    """单帧检测记录：bbox / confidence / class / track_id。"""

    __tablename__ = "detection"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("analysis_task.id", ondelete="CASCADE"), index=True
    )
    frame_index: Mapped[int] = mapped_column(Integer)
    track_id: Mapped[int | None] = mapped_column(Integer)  # 关联跟踪 ID，可为空
    class_name: Mapped[str] = mapped_column(String(32), default="person")
    confidence: Mapped[float] = mapped_column(Float)
    bbox: Mapped[list] = mapped_column(JSON)  # [x1, y1, x2, y2]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
