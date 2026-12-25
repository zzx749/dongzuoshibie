from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class InteractionRecord(Base):
    """护工与老人交互状态记录（每任务每帧最多一条）。

    state 为平滑后状态，raw_state 为原始几何判定（便于调试）；
    身份一致性、算法版本与参数配置一并记录以便追溯。
    """

    __tablename__ = "interaction_record"
    __table_args__ = (
        UniqueConstraint("task_id", "frame_index", name="uq_interaction_task_frame"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("analysis_task.id", ondelete="CASCADE"), index=True
    )
    care_order_id: Mapped[int | None] = mapped_column(
        ForeignKey("care_order.id", ondelete="SET NULL")
    )
    frame_index: Mapped[int] = mapped_column(Integer)
    timestamp: Mapped[float] = mapped_column(Float)
    caregiver_track_id: Mapped[int | None] = mapped_column(Integer)
    elder_track_id: Mapped[int | None] = mapped_column(Integer)
    caregiver_person_id: Mapped[int | None] = mapped_column(Integer)
    elder_person_id: Mapped[int | None] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(32))  # 平滑后
    raw_state: Mapped[str | None] = mapped_column(String(32))
    distance_center: Mapped[float | None] = mapped_column(Float)  # 像素
    distance_normalized: Mapped[float | None] = mapped_column(Float)  # 归一化
    distance_bbox: Mapped[float | None] = mapped_column(Float)  # 像素
    iou: Mapped[float | None] = mapped_column(Float)
    relative_direction: Mapped[str | None] = mapped_column(String(16))
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    is_observed: Mapped[bool] = mapped_column(Boolean, default=False)
    quality_status: Mapped[str] = mapped_column(String(16), default="unobserved")
    reason: Mapped[str | None] = mapped_column(String(48))
    algorithm_version: Mapped[str | None] = mapped_column(String(16))
    algorithm_config: Mapped[str | None] = mapped_column(Text)  # 本次使用的参数 JSON
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
