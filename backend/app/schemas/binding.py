from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class BindingCreate(BaseModel):
    track_id: int
    person_id: int
    role: Literal["CAREGIVER", "ELDER"]
    bound_by: str | None = None
    remark: str | None = None


class BindingUpdate(BaseModel):
    person_id: int | None = None
    role: Literal["CAREGIVER", "ELDER"] | None = None
    bound_by: str | None = None
    remark: str | None = None


class BindingOut(BaseModel):
    id: int
    task_id: int
    track_id: int
    person_id: int
    person_name: str
    person_code: str
    role: str
    binding_status: str
    bound_at: datetime
    released_at: datetime | None = None
    bound_by: str | None = None
    remark: str | None = None
