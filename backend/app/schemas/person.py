from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator


class PersonCreate(BaseModel):
    person_code: str
    name: str
    person_type: Literal["CAREGIVER", "ELDER"]
    gender: str | None = None
    age: int | None = None
    phone: str | None = None
    department: str | None = None
    remark: str | None = None

    @field_validator("person_code", "name")
    @classmethod
    def not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("不能为空")
        return v

    @field_validator("age")
    @classmethod
    def age_valid(cls, v: int | None) -> int | None:
        if v is not None and not (0 <= v <= 150):
            raise ValueError("年龄必须在 0-150 之间")
        return v


class PersonUpdate(BaseModel):
    name: str | None = None
    gender: str | None = None
    age: int | None = None
    phone: str | None = None
    department: str | None = None
    status: Literal["ACTIVE", "DISABLED"] | None = None
    remark: str | None = None

    @field_validator("age")
    @classmethod
    def age_valid(cls, v: int | None) -> int | None:
        if v is not None and not (0 <= v <= 150):
            raise ValueError("年龄必须在 0-150 之间")
        return v


class PersonOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    person_code: str
    name: str
    person_type: str
    gender: str | None = None
    age: int | None = None
    phone: str | None = None
    department: str | None = None
    status: str
    remark: str | None = None
    created_at: datetime
    updated_at: datetime
