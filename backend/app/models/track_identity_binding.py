from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class TrackIdentityBinding(Base):
    """track_id（视频跟踪编号）与人员档案的身份绑定。

    binding_status: ACTIVE / RELEASED；解除或重绑时历史记录保留（不物理删除）。
    """

    __tablename__ = "track_identity_binding"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("analysis_task.id", ondelete="CASCADE"), index=True
    )
    track_id: Mapped[int] = mapped_column(Integer)
    person_id: Mapped[int] = mapped_column(
        ForeignKey("person_profile.id", ondelete="RESTRICT")
    )
    role: Mapped[str] = mapped_column(String(16))  # CAREGIVER | ELDER
    binding_status: Mapped[str] = mapped_column(String(16), default="ACTIVE")  # ACTIVE | RELEASED
    bound_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    released_at: Mapped[datetime | None] = mapped_column(DateTime)
    bound_by: Mapped[str | None] = mapped_column(String(64))
    remark: Mapped[str | None] = mapped_column(Text)

    person = relationship("PersonProfile", lazy="joined")
