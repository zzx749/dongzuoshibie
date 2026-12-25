"""track_id 与人员身份绑定接口（任务级，事务 + 业务规则校验）。"""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import (
    AnalysisTask,
    CareOrder,
    Detection,
    PersonProfile,
    TrackIdentityBinding,
)
from app.schemas.binding import BindingCreate, BindingOut, BindingUpdate
from app.services.order_service import refresh_order_status

router = APIRouter(prefix="/api/tasks", tags=["bindings"])


def _binding_out(b: TrackIdentityBinding) -> BindingOut:
    return BindingOut(
        id=b.id,
        task_id=b.task_id,
        track_id=b.track_id,
        person_id=b.person_id,
        person_name=b.person.name if b.person else "",
        person_code=b.person.person_code if b.person else "",
        role=b.role,
        binding_status=b.binding_status,
        bound_at=b.bound_at,
        released_at=b.released_at,
        bound_by=b.bound_by,
        remark=b.remark,
    )


def _role_label(role: str) -> str:
    return "护工" if role == "CAREGIVER" else "老人"


def _check_order_person_match(db: Session, task_id: int, person_id: int, role: str) -> None:
    """任务关联工单时：护工角色只能绑定工单指定护工，老人角色只能绑定工单指定老人。

    无工单的任务不强制（独立检测模式）。
    """
    order = db.query(CareOrder).filter(CareOrder.task_id == task_id).first()
    if order is None:
        return
    if order.status == "CANCELLED":
        raise HTTPException(400, "工单已取消，不能绑定身份")
    expected_id = order.caregiver_id if role == "CAREGIVER" else order.elder_id
    if person_id != expected_id:
        person = db.get(PersonProfile, person_id)
        expected = db.get(PersonProfile, expected_id)
        role_label = _role_label(role)
        raise HTTPException(
            400,
            f"该工单指定的{role_label}为 {expected.name if expected else expected_id}，"
            f"不能绑定 {person.name if person else person_id}",
        )


def _refresh_order_after_binding(db: Session, task_id: int) -> None:
    order = db.query(CareOrder).filter(CareOrder.task_id == task_id).first()
    if order is not None:
        refresh_order_status(order.id, db)
        db.add(order)


@router.get("/{task_id}/bindings", response_model=list[BindingOut])
def list_bindings(
    task_id: int,
    status: str | None = None,
    db: Session = Depends(get_db),
):
    """任务的全部绑定历史（含已解除），可按 status 过滤。"""
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    q = db.query(TrackIdentityBinding).filter(TrackIdentityBinding.task_id == task_id)
    if status:
        q = q.filter(TrackIdentityBinding.binding_status == status)
    rows = q.order_by(TrackIdentityBinding.id.desc()).all()
    return [_binding_out(b) for b in rows]


@router.post("/{task_id}/bindings", response_model=BindingOut)
def create_binding(
    task_id: int,
    body: BindingCreate,
    db: Session = Depends(get_db),
):
    """创建身份绑定（事务内完成全部业务规则校验）。"""
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")

    person = db.get(PersonProfile, body.person_id)
    if person is None:
        raise HTTPException(404, "人员档案不存在")
    if person.status != "ACTIVE":
        raise HTTPException(400, f"人员 {person.name} 已停用，不能绑定")
    if person.person_type != body.role:
        raise HTTPException(400, f"人员类型({person.person_type})与角色({body.role})不匹配")

    belongs = (
        db.query(Detection)
        .filter(Detection.task_id == task_id, Detection.track_id == body.track_id)
        .first()
    )
    if belongs is None:
        raise HTTPException(400, f"track_id {body.track_id} 不属于该任务，不能跨任务绑定")

    # 工单指定人员一致性校验（任务关联工单时强制）
    _check_order_person_match(db, task_id, body.person_id, body.role)

    dup_track = (
        db.query(TrackIdentityBinding)
        .filter(
            TrackIdentityBinding.task_id == task_id,
            TrackIdentityBinding.track_id == body.track_id,
            TrackIdentityBinding.binding_status == "ACTIVE",
        )
        .first()
    )
    if dup_track is not None:
        raise HTTPException(409, f"track_id {body.track_id} 已绑定给 {dup_track.person.name}")

    dup_person = (
        db.query(TrackIdentityBinding)
        .filter(
            TrackIdentityBinding.task_id == task_id,
            TrackIdentityBinding.person_id == body.person_id,
            TrackIdentityBinding.binding_status == "ACTIVE",
        )
        .first()
    )
    if dup_person is not None:
        raise HTTPException(409, f"人员 {person.name} 已绑定 track_id {dup_person.track_id}")

    other_role = (
        db.query(TrackIdentityBinding)
        .filter(
            TrackIdentityBinding.task_id == task_id,
            TrackIdentityBinding.role == body.role,
            TrackIdentityBinding.binding_status == "ACTIVE",
        )
        .first()
    )
    if other_role is not None:
        raise HTTPException(409, f"该任务已绑定{_role_label(body.role)}（track_id {other_role.track_id}）")

    binding = TrackIdentityBinding(
        task_id=task_id,
        track_id=body.track_id,
        person_id=body.person_id,
        role=body.role,
        binding_status="ACTIVE",
        bound_at=datetime.now(),
        bound_by=body.bound_by,
        remark=body.remark,
    )
    db.add(binding)
    db.commit()
    db.refresh(binding)
    _refresh_order_after_binding(db, task_id)
    db.commit()
    return _binding_out(binding)


@router.post("/{task_id}/bindings/{binding_id}/release", response_model=BindingOut)
def release_binding(
    task_id: int,
    binding_id: int,
    db: Session = Depends(get_db),
):
    """解除绑定（历史记录保留，置为 RELEASED）。"""
    binding = db.get(TrackIdentityBinding, binding_id)
    if binding is None:
        raise HTTPException(404, "绑定记录不存在")
    if binding.task_id != task_id:
        raise HTTPException(400, "绑定记录不属于该任务")
    if binding.binding_status != "ACTIVE":
        raise HTTPException(400, "绑定已解除")
    binding.binding_status = "RELEASED"
    binding.released_at = datetime.now()
    db.commit()
    db.refresh(binding)
    _refresh_order_after_binding(db, task_id)
    db.commit()
    return _binding_out(binding)


@router.put("/{task_id}/bindings/{binding_id}", response_model=BindingOut)
def update_binding(
    task_id: int,
    binding_id: int,
    body: BindingUpdate,
    db: Session = Depends(get_db),
):
    """重新绑定：更换人员/角色时释放旧记录并新建 ACTIVE 记录（历史保留，事务内）。"""
    binding = db.get(TrackIdentityBinding, binding_id)
    if binding is None:
        raise HTTPException(404, "绑定记录不存在")
    if binding.task_id != task_id:
        raise HTTPException(400, "绑定记录不属于该任务")

    if body.person_id is not None and (
        body.person_id != binding.person_id
        or (body.role is not None and body.role != binding.role)
    ):
        person = db.get(PersonProfile, body.person_id)
        if person is None:
            raise HTTPException(404, "人员档案不存在")
        if person.status != "ACTIVE":
            raise HTTPException(400, f"人员 {person.name} 已停用，不能绑定")
        new_role = body.role or person.person_type
        if person.person_type != new_role:
            raise HTTPException(400, f"人员类型({person.person_type})与角色({new_role})不匹配")

        # 工单指定人员一致性校验（重绑同样强制）
        _check_order_person_match(db, task_id, body.person_id, new_role)

        dup_person = (
            db.query(TrackIdentityBinding)
            .filter(
                TrackIdentityBinding.task_id == task_id,
                TrackIdentityBinding.person_id == body.person_id,
                TrackIdentityBinding.binding_status == "ACTIVE",
                TrackIdentityBinding.id != binding.id,
            )
            .first()
        )
        if dup_person is not None:
            raise HTTPException(409, f"人员 {person.name} 已绑定 track_id {dup_person.track_id}")

        other_role = (
            db.query(TrackIdentityBinding)
            .filter(
                TrackIdentityBinding.task_id == task_id,
                TrackIdentityBinding.role == new_role,
                TrackIdentityBinding.binding_status == "ACTIVE",
                TrackIdentityBinding.id != binding.id,
            )
            .first()
        )
        if other_role is not None:
            raise HTTPException(409, f"该任务已绑定{_role_label(new_role)}（track_id {other_role.track_id}）")

        # 释放旧记录 + 新建记录（同一事务，历史保留）
        binding.binding_status = "RELEASED"
        binding.released_at = datetime.now()
        new_binding = TrackIdentityBinding(
            task_id=task_id,
            track_id=binding.track_id,
            person_id=body.person_id,
            role=new_role,
            binding_status="ACTIVE",
            bound_at=datetime.now(),
            bound_by=body.bound_by,
            remark=body.remark,
        )
        db.add(binding)
        db.add(new_binding)
        db.commit()
        db.refresh(new_binding)
        _refresh_order_after_binding(db, task_id)
        db.commit()
        return _binding_out(new_binding)

    # 仅更新备注 / 操作人
    if body.remark is not None:
        binding.remark = body.remark
    if body.bound_by is not None:
        binding.bound_by = body.bound_by
    db.commit()
    db.refresh(binding)
    return _binding_out(binding)
