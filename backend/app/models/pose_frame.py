from datetime import datetime

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class PoseFrame(Base):
    """人体姿态关键点记录（每人每帧一条，护工/老人分别维护）。

    - keypoints: 17×3 [[x, y, confidence], ...]，原视频坐标（coordinate_space=original）
    - keypoint_valid_mask: 长度 17，逐个标记关键点有效性
    - 目标缺失时仍保存记录，quality_status=missing，不静默跳过
    """

    __tablename__ = "pose_frame"
    __table_args__ = (
        UniqueConstraint("task_id", "track_id", "frame_index", name="uq_pose_task_track_frame"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("analysis_task.id", ondelete="CASCADE"), index=True
    )
    care_order_id: Mapped[int | None] = mapped_column(
        ForeignKey("care_order.id", ondelete="SET NULL")
    )
    track_id: Mapped[int] = mapped_column(Integer, index=True)
    person_id: Mapped[int | None] = mapped_column(Integer)
    role: Mapped[str | None] = mapped_column(String(16))  # CAREGIVER | ELDER
    frame_index: Mapped[int] = mapped_column(Integer, index=True)
    timestamp: Mapped[float] = mapped_column(Float)
    bbox: Mapped[list | None] = mapped_column(JSON)  # [x1, y1, x2, y2] 原坐标
    keypoints: Mapped[list | None] = mapped_column(JSON)  # 17×3 [x, y, conf]
    keypoint_valid_mask: Mapped[list | None] = mapped_column(JSON)  # 17 个 0/1
    quality_status: Mapped[str] = mapped_column(String(16), default="missing")
    # observed | low_confidence | missing | invalid
    reason: Mapped[str | None] = mapped_column(String(64))
    coordinate_space: Mapped[str] = mapped_column(String(16), default="original")
    model_version: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
