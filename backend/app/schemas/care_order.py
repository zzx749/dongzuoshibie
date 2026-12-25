from datetime import datetime

from pydantic import BaseModel, ConfigDict, field_validator


class CareOrderCreate(BaseModel):
    order_code: str
    caregiver_id: int
    elder_id: int
    video_id: int | None = None
    service_start_time: datetime | None = None
    service_end_time: datetime | None = None
    service_description: str | None = None
    remark: str | None = None

    @field_validator("order_code")
    @classmethod
    def not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("工单编号不能为空")
        return v


class CareOrderUpdate(BaseModel):
    caregiver_id: int | None = None
    elder_id: int | None = None
    service_start_time: datetime | None = None
    service_end_time: datetime | None = None
    service_description: str | None = None
    remark: str | None = None
    status: str | None = None


class LinkVideoIn(BaseModel):
    video_id: int


class CareOrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    order_code: str
    caregiver_id: int
    elder_id: int
    caregiver_name: str | None = None
    elder_name: str | None = None
    video_id: int | None = None
    task_id: int | None = None
    service_start_time: datetime | None = None
    service_end_time: datetime | None = None
    status: str
    service_description: str | None = None
    remark: str | None = None
    created_at: datetime
    updated_at: datetime


class CareOrderLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    order_id: int
    change_desc: str
    created_at: datetime
