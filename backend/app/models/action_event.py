from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ActionEvent(Base):
    """护理动作分类事件（片段级，记录执行者与照护对象）。"""

    __tablename__ = "action_event"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("analysis_task.id", ondelete="CASCADE"), index=True
    )
    care_order_id: Mapped[int | None] = mapped_column(
        ForeignKey("care_order.id", ondelete="SET NULL")
    )
    actor_track_id: Mapped[int | None] = mapped_column(Integer)  # 执行者（护工）
    actor_person_id: Mapped[int | None] = mapped_column(Integer)
    actor_role: Mapped[str | None] = mapped_column(String(16))
    target_track_id: Mapped[int | None] = mapped_column(Integer)  # 被照护对象（老人）
    target_person_id: Mapped[int | None] = mapped_column(Integer)
    target_role: Mapped[str | None] = mapped_column(String(16))
    action_class: Mapped[str] = mapped_column(String(32))
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    start_frame: Mapped[int] = mapped_column(Integer)
    end_frame: Mapped[int] = mapped_column(Integer)
    start_time: Mapped[float] = mapped_column(Float)
    end_time: Mapped[float] = mapped_column(Float)
    trigger_state: Mapped[str | None] = mapped_column(String(32))  # 触发交互状态
    model_version: Mapped[str | None] = mapped_column(String(32))
    dataset_version: Mapped[str | None] = mapped_column(String(32))
    extra: Mapped[dict | None] = mapped_column(JSON)  # 附加信息（如类概率）
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
