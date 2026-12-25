from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class FrameQuality(Base):
    """低质帧处理记录（每任务每帧一条）。

    - 遮挡面积>50% / 模糊 / 过曝 → is_trusted=False 并记录 reasons
    - quality_score: 0-100 数据质量分值，供下游过滤
    - 不可信帧用相邻可信帧姿态关键点线性插值补全（interpolated=True）
    """

    __tablename__ = "frame_quality"
    __table_args__ = (
        UniqueConstraint("task_id", "frame_index", name="uq_quality_task_frame"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("analysis_task.id", ondelete="CASCADE"), index=True
    )
    frame_index: Mapped[int] = mapped_column(Integer)
    timestamp: Mapped[float] = mapped_column(Float)
    quality_score: Mapped[float] = mapped_column(Float, default=100.0)
    is_trusted: Mapped[bool] = mapped_column(Boolean, default=True)
    reasons: Mapped[list | None] = mapped_column(JSON)  # ["BLUR","OVEREXPOSED","OCCLUDED"] 或 []
    blur_score: Mapped[float] = mapped_column(Float, default=0.0)  # Laplacian 方差
    mean_brightness: Mapped[float] = mapped_column(Float, default=0.0)
    overexposed_ratio: Mapped[float] = mapped_column(Float, default=0.0)
    occlusion_ratio: Mapped[float] = mapped_column(Float, default=0.0)
    interpolated: Mapped[bool] = mapped_column(Boolean, default=False)
    interpolated_keypoints: Mapped[dict | None] = mapped_column(JSON)  # {role: 17×3}
    algorithm_version: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
