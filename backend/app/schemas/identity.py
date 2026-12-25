from pydantic import BaseModel

from app.schemas.binding import BindingOut


class IdentityStatusOut(BaseModel):
    care_order_id: int
    task_id: int | None = None
    video_id: int | None = None
    caregiver: BindingOut | None = None
    elder: BindingOut | None = None
    unbound_tracks: list[int] = []
    caregiver_consistent: bool = False
    elder_consistent: bool = False
    consistent: bool = False
