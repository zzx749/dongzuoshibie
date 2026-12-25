from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class CareOrder(Base):
    """照护工单：一名护工 + 一名老人 + 可选视频/分析任务。"""

    __tablename__ = "care_order"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    caregiver_id: Mapped[int] = mapped_column(
        ForeignKey("person_profile.id", ondelete="RESTRICT"), nullable=False
    )
    elder_id: Mapped[int] = mapped_column(
        ForeignKey("person_profile.id", ondelete="RESTRICT"), nullable=False
    )
    video_id: Mapped[int | None] = mapped_column(
        ForeignKey("video_source.id", ondelete="SET NULL")
    )
    task_id: Mapped[int | None] = mapped_column(
        ForeignKey("analysis_task.id", ondelete="SET NULL")
    )
    service_start_time: Mapped[datetime | None] = mapped_column(DateTime)
    service_end_time: Mapped[datetime | None] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(32), default="CREATED")
    service_description: Mapped[str | None] = mapped_column(Text)
    remark: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, onupdate=datetime.now
    )

    caregiver = relationship(
        "PersonProfile", foreign_keys=[caregiver_id], lazy="joined"
    )
    elder = relationship("PersonProfile", foreign_keys=[elder_id], lazy="joined")
    video = relationship("VideoSource")
    task = relationship("AnalysisTask")


class CareOrderLog(Base):
    """工单重要变更日志（变更前后内容，可追溯）。"""

    __tablename__ = "care_order_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("care_order.id", ondelete="CASCADE"), index=True
    )
    change_desc: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
