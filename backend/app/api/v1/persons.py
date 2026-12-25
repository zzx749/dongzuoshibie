"""人员档案接口：护工 / 老人 CRUD、搜索、软停用。"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import PersonProfile
from app.schemas.person import PersonCreate, PersonOut, PersonUpdate

router = APIRouter(prefix="/api/persons", tags=["persons"])


@router.get("", response_model=list[PersonOut])
def list_persons(
    person_type: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
    db: Session = Depends(get_db),
):
    """人员列表（可按类型 / 状态 / 姓名或编号关键字筛选）。"""
    q = db.query(PersonProfile)
    if person_type:
        q = q.filter(PersonProfile.person_type == person_type)
    if status:
        q = q.filter(PersonProfile.status == status)
    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        q = q.filter(or_(PersonProfile.name.like(kw), PersonProfile.person_code.like(kw)))
    return q.order_by(PersonProfile.id.desc()).all()


@router.post("", response_model=PersonOut)
def create_person(body: PersonCreate, db: Session = Depends(get_db)):
    if db.query(PersonProfile).filter(PersonProfile.person_code == body.person_code).first():
        raise HTTPException(400, f"人员编号 {body.person_code} 已存在")
    person = PersonProfile(**body.model_dump())
    db.add(person)
    db.commit()
    db.refresh(person)
    return person


@router.get("/{person_id}", response_model=PersonOut)
def get_person(person_id: int, db: Session = Depends(get_db)):
    person = db.get(PersonProfile, person_id)
    if person is None:
        raise HTTPException(404, "人员档案不存在")
    return person


@router.put("/{person_id}", response_model=PersonOut)
def update_person(person_id: int, body: PersonUpdate, db: Session = Depends(get_db)):
    """修改档案。人员编号(person_code)与类型(person_type)不可修改，保证身份一致性。"""
    person = db.get(PersonProfile, person_id)
    if person is None:
        raise HTTPException(404, "人员档案不存在")
    data = body.model_dump(exclude_unset=True)
    for key, value in data.items():
        setattr(person, key, value)
    db.commit()
    db.refresh(person)
    return person


@router.delete("/{person_id}")
def disable_person(person_id: int, db: Session = Depends(get_db)):
    """停用（软删除）人员档案；历史工单与绑定记录保留，不级联删除。"""
    person = db.get(PersonProfile, person_id)
    if person is None:
        raise HTTPException(404, "人员档案不存在")
    if person.status == "DISABLED":
        return {"ok": True, "person_id": person_id, "status": "DISABLED"}
    person.status = "DISABLED"
    db.commit()
    return {"ok": True, "person_id": person_id, "status": "DISABLED"}
