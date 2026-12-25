"""照护工单接口：CRUD、关联视频、变更日志、身份状态。"""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import (
    CareOrder,
    CareOrderLog,
    Detection,
    PersonProfile,
    TrackIdentityBinding,
    VideoSource,
)
from app.schemas.binding import BindingOut
from app.schemas.care_order import (
    CareOrderCreate,
    CareOrderLogOut,
    CareOrderOut,
    CareOrderUpdate,
    LinkVideoIn,
)
from app.schemas.identity import IdentityStatusOut
from app.services.order_service import refresh_order_status

router = APIRouter(prefix="/api/care-orders", tags=["care-orders"])


def _get_order_or_404(db: Session, order_id: int) -> CareOrder:
    order = db.get(CareOrder, order_id)
    if order is None:
        raise HTTPException(404, "工单不存在")
    return order


def _out(order: CareOrder) -> CareOrderOut:
    return CareOrderOut(
        id=order.id,
        order_code=order.order_code,
        caregiver_id=order.caregiver_id,
        elder_id=order.elder_id,
        caregiver_name=order.caregiver.name if order.caregiver else None,
        elder_name=order.elder.name if order.elder else None,
        video_id=order.video_id,
        task_id=order.task_id,
        service_start_time=order.service_start_time,
        service_end_time=order.service_end_time,
        status=order.status,
        service_description=order.service_description,
        remark=order.remark,
        created_at=order.created_at,
        updated_at=order.updated_at,
    )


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


def _check_video_occupied(db: Session, video_id: int, exclude_order_id: int | None = None) -> None:
    occupied = (
        db.query(CareOrder)
        .filter(
            CareOrder.video_id == video_id,
            CareOrder.status != "CANCELLED",
        )
        .filter(CareOrder.id != exclude_order_id if exclude_order_id is not None else True)
        .first()
    )
    if occupied is not None:
        raise HTTPException(409, f"该视频已被工单 {occupied.order_code} 关联，不能重复占用")


@router.get("", response_model=list[CareOrderOut])
def list_orders(
    status: str | None = None,
    keyword: str | None = None,
    db: Session = Depends(get_db),
):
    q = db.query(CareOrder)
    if status:
        q = q.filter(CareOrder.status == status)
    if keyword and keyword.strip():
        q = q.filter(CareOrder.order_code.like(f"%{keyword.strip()}%"))
    return [_out(o) for o in q.order_by(CareOrder.id.desc()).all()]


@router.post("", response_model=CareOrderOut)
def create_order(body: CareOrderCreate, db: Session = Depends(get_db)):
    caregiver = db.get(PersonProfile, body.caregiver_id)
    elder = db.get(PersonProfile, body.elder_id)
    if caregiver is None or elder is None:
        raise HTTPException(404, "护工或老人档案不存在")
    if caregiver.person_type != "CAREGIVER":
        raise HTTPException(400, "caregiver_id 必须对应护工档案")
    if elder.person_type != "ELDER":
        raise HTTPException(400, "elder_id 必须对应老人档案")
    if caregiver.id == elder.id:
        raise HTTPException(400, "护工和老人不能是同一个人")
    if caregiver.status != "ACTIVE" or elder.status != "ACTIVE":
        raise HTTPException(400, "所选人员已停用")
    if db.query(CareOrder).filter(CareOrder.order_code == body.order_code).first():
        raise HTTPException(400, f"工单编号 {body.order_code} 已存在")
    if body.video_id:
        video = db.get(VideoSource, body.video_id)
        if video is None:
            raise HTTPException(404, "视频不存在")
        _check_video_occupied(db, body.video_id)

    order = CareOrder(**body.model_dump())
    db.add(order)
    db.flush()
    db.add(CareOrderLog(order_id=order.id, change_desc=f"创建工单：护工[{caregiver.name}] 老人[{elder.name}]"))
    db.commit()
    db.refresh(order)
    return _out(order)


@router.get("/{order_id}", response_model=CareOrderOut)
def get_order(order_id: int, db: Session = Depends(get_db)):
    order = _get_order_or_404(db, order_id)
    refresh_order_status(order.id, db)
    db.commit()
    db.refresh(order)
    return _out(order)


@router.put("/{order_id}", response_model=CareOrderOut)
def update_order(order_id: int, body: CareOrderUpdate, db: Session = Depends(get_db)):
    order = _get_order_or_404(db, order_id)
    if order.status == "CANCELLED":
        raise HTTPException(400, "工单已取消，不能修改")
    data = body.model_dump(exclude_unset=True)

    identity_changed = ("caregiver_id" in data or "elder_id" in data) and (
        data.get("caregiver_id", order.caregiver_id) != order.caregiver_id
        or data.get("elder_id", order.elder_id) != order.elder_id
    )
    if identity_changed and order.task_id:
        # 按角色粒度限制：更换护工前须先解除护工绑定；更换老人前须先解除老人绑定。
        # 工单已完成（两个角色均有效绑定）时，任一身份变更都会被下列检查拦截。
        if data.get("caregiver_id", order.caregiver_id) != order.caregiver_id:
            active_cg = (
                db.query(TrackIdentityBinding)
                .filter(
                    TrackIdentityBinding.task_id == order.task_id,
                    TrackIdentityBinding.role == "CAREGIVER",
                    TrackIdentityBinding.binding_status == "ACTIVE",
                )
                .first()
            )
            if active_cg is not None:
                raise HTTPException(400, "该工单存在有效护工绑定，请先解除后再更换护工")
        if data.get("elder_id", order.elder_id) != order.elder_id:
            active_el = (
                db.query(TrackIdentityBinding)
                .filter(
                    TrackIdentityBinding.task_id == order.task_id,
                    TrackIdentityBinding.role == "ELDER",
                    TrackIdentityBinding.binding_status == "ACTIVE",
                )
                .first()
            )
            if active_el is not None:
                raise HTTPException(400, "该工单存在有效老人绑定，请先解除后再更换老人")

    old_cg = order.caregiver.name if order.caregiver else ""
    old_el = order.elder.name if order.elder else ""
    if "caregiver_id" in data and data["caregiver_id"] != order.caregiver_id:
        cg = db.get(PersonProfile, data["caregiver_id"])
        if cg is None:
            raise HTTPException(404, "护工档案不存在")
        if cg.person_type != "CAREGIVER":
            raise HTTPException(400, "caregiver_id 必须对应护工档案")
        if cg.status != "ACTIVE":
            raise HTTPException(400, "护工已停用")
    if "elder_id" in data and data["elder_id"] != order.elder_id:
        el = db.get(PersonProfile, data["elder_id"])
        if el is None:
            raise HTTPException(404, "老人档案不存在")
        if el.person_type != "ELDER":
            raise HTTPException(400, "elder_id 必须对应老人档案")
        if el.status != "ACTIVE":
            raise HTTPException(400, "老人已停用")
    if data.get("caregiver_id") == data.get("elder_id"):
        raise HTTPException(400, "护工和老人不能是同一个人")

    for key, value in data.items():
        setattr(order, key, value)
    if identity_changed:
        new_cg = db.get(PersonProfile, order.caregiver_id).name
        new_el = db.get(PersonProfile, order.elder_id).name
        db.add(CareOrderLog(order_id=order.id, change_desc=f"身份关系变更：护工[{old_cg}→{new_cg}] 老人[{old_el}→{new_el}]"))
    db.commit()
    db.refresh(order)
    return _out(order)


@router.post("/{order_id}/link-video", response_model=CareOrderOut)
def link_video(order_id: int, body: LinkVideoIn, db: Session = Depends(get_db)):
    order = _get_order_or_404(db, order_id)
    if order.status == "CANCELLED":
        raise HTTPException(400, "工单已取消，不能关联视频")
    video = db.get(VideoSource, body.video_id)
    if video is None:
        raise HTTPException(404, "视频不存在")
    if video.source_type != "file":
        raise HTTPException(400, "只能关联本地文件视频")
    _check_video_occupied(db, body.video_id, exclude_order_id=order_id)
    order.video_id = body.video_id
    if order.status == "CREATED":
        order.status = "VIDEO_LINKED"
    db.add(CareOrderLog(order_id=order.id, change_desc=f"关联视频 #{body.video_id}"))
    db.commit()
    db.refresh(order)
    return _out(order)


@router.post("/{order_id}/cancel")
def cancel_order(order_id: int, db: Session = Depends(get_db)):
    order = _get_order_or_404(db, order_id)
    if order.status == "CANCELLED":
        return {"ok": True, "order_id": order_id}
    order.status = "CANCELLED"
    db.add(CareOrderLog(order_id=order.id, change_desc="取消工单"))
    db.commit()
    return {"ok": True, "order_id": order_id}


@router.get("/{order_id}/logs", response_model=list[CareOrderLogOut])
def order_logs(order_id: int, db: Session = Depends(get_db)):
    order = _get_order_or_404(db, order_id)
    return (
        db.query(CareOrderLog)
        .filter(CareOrderLog.order_id == order.id)
        .order_by(CareOrderLog.id.desc())
        .all()
    )


@router.get("/{order_id}/identity-status", response_model=IdentityStatusOut)
def identity_status(order_id: int, db: Session = Depends(get_db)):
    """工单身份确认状态：护工/老人绑定情况 + 未绑定 track_id。"""
    order = _get_order_or_404(db, order_id)
    refresh_order_status(order.id, db)
    db.commit()

    active: list[TrackIdentityBinding] = []
    if order.task_id:
        active = (
            db.query(TrackIdentityBinding)
            .filter(
                TrackIdentityBinding.task_id == order.task_id,
                TrackIdentityBinding.binding_status == "ACTIVE",
            )
            .all()
        )
    caregiver = next((b for b in active if b.role == "CAREGIVER"), None)
    elder = next((b for b in active if b.role == "ELDER"), None)
    caregiver_consistent = caregiver is not None and caregiver.person_id == order.caregiver_id
    elder_consistent = elder is not None and elder.person_id == order.elder_id

    unbound: list[int] = []
    if order.task_id:
        track_ids = (
            db.query(Detection.track_id)
            .filter(
                Detection.task_id == order.task_id,
                Detection.track_id.isnot(None),
            )
            .distinct()
            .all()
        )
        all_tracks = {t[0] for t in track_ids}
        bound = {b.track_id for b in active}
        unbound = sorted(all_tracks - bound)

    return IdentityStatusOut(
        care_order_id=order.id,
        task_id=order.task_id,
        video_id=order.video_id,
        caregiver=_binding_out(caregiver) if caregiver else None,
        elder=_binding_out(elder) if elder else None,
        unbound_tracks=unbound,
        caregiver_consistent=caregiver_consistent,
        elder_consistent=elder_consistent,
        consistent=caregiver_consistent and elder_consistent,
    )
