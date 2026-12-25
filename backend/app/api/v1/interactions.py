"""交互状态分析接口：查询 / 单帧 / 统计 / 配置 / 幂等重算。"""
import json
import threading

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.models import (
    AnalysisTask,
    CareOrder,
    Detection,
    DetectionFrame,
    InteractionRecord,
    TrackIdentityBinding,
    VideoSource,
)
from app.schemas.interaction import (
    InteractionConfigOut,
    InteractionListOut,
    InteractionOut,
    InteractionSummaryOut,
    StateStatOut,
)
from app.services.interaction import InteractionAnalyzer, extract_bound_observations

router = APIRouter(tags=["interactions"])

# 每任务交互重算锁，保证同一任务不同时执行多个重算
_analyze_locks: dict[int, threading.Lock] = {}
_analyze_locks_guard = threading.Lock()


def _get_task_lock(task_id: int) -> threading.Lock:
    with _analyze_locks_guard:
        if task_id not in _analyze_locks:
            _analyze_locks[task_id] = threading.Lock()
        return _analyze_locks[task_id]


def _record_out(r: InteractionRecord) -> InteractionOut:
    return InteractionOut(
        task_id=r.task_id,
        care_order_id=r.care_order_id,
        frame_index=r.frame_index,
        timestamp=r.timestamp,
        caregiver_track_id=r.caregiver_track_id,
        elder_track_id=r.elder_track_id,
        caregiver_person_id=r.caregiver_person_id,
        elder_person_id=r.elder_person_id,
        state=r.state,
        raw_state=r.raw_state,
        distance_center=r.distance_center,
        distance_normalized=r.distance_normalized,
        distance_bbox=r.distance_bbox,
        iou=r.iou,
        relative_direction=r.relative_direction,
        confidence=r.confidence,
        is_observed=r.is_observed,
        quality_status=r.quality_status,
        reason=r.reason,
        algorithm_version=r.algorithm_version,
    )


def _compute_summary(task_id: int, care_order_id: int | None, records: list[InteractionRecord]) -> InteractionSummaryOut:
    states: dict[str, int] = {}
    dur: dict[str, float] = {}
    reason_counts: dict[str, int] = {}
    change_count = 0
    n = len(records)
    for i, r in enumerate(records):
        states[r.state] = states.get(r.state, 0) + 1
        dur[r.state] = dur.get(r.state, 0.0)
        if r.reason:
            reason_counts[r.reason] = reason_counts.get(r.reason, 0) + 1
        # 按视频时间戳计算本帧时长（最后帧用前向帧间隔近似）
        if i < n - 1:
            dt = records[i + 1].timestamp - r.timestamp
        elif i > 0:
            dt = r.timestamp - records[i - 1].timestamp
        else:
            dt = 0.0
        if dt > 0:
            dur[r.state] += dt
        if i > 0 and r.state != records[i - 1].state:
            change_count += 1
    valid = sum(1 for r in records if r.is_observed)
    analyzable = sum(1 for r in records if r.state != "UNKNOWN")
    return InteractionSummaryOut(
        task_id=task_id,
        care_order_id=care_order_id,
        total_frames=n,
        valid_observed_frames=valid,
        analyzable_frames=analyzable,
        state_change_count=change_count,
        states=[StateStatOut(state=s, frames=f, duration=round(dur.get(s, 0.0), 3)) for s, f in states.items()],
        reason_counts=reason_counts,
    )


def _load_binding_context(db: Session, task_id: int) -> tuple[CareOrder, TrackIdentityBinding | None, TrackIdentityBinding | None]:
    order = db.query(CareOrder).filter(CareOrder.task_id == task_id).first()
    bindings = (
        db.query(TrackIdentityBinding)
        .filter(
            TrackIdentityBinding.task_id == task_id,
            TrackIdentityBinding.binding_status == "ACTIVE",
        )
        .all()
    )
    cg_b = next((b for b in bindings if b.role == "CAREGIVER"), None)
    el_b = next((b for b in bindings if b.role == "ELDER"), None)
    return order, cg_b, el_b


@router.get("/api/interactions/config", response_model=InteractionConfigOut)
def get_interaction_config():
    return InteractionConfigOut(
        algorithm_version=settings.interaction_algorithm_version,
        params={k: v for k, v in settings.interaction_params.items()},
    )


@router.get("/api/tasks/{task_id}/interactions", response_model=InteractionListOut)
def list_interactions(
    task_id: int,
    state: str | None = None,
    frame_min: int | None = None,
    frame_max: int | None = None,
    time_min: float | None = None,
    time_max: float | None = None,
    page: int = 1,
    page_size: int = 200,
    db: Session = Depends(get_db),
):
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    q = db.query(InteractionRecord).filter(InteractionRecord.task_id == task_id)
    if state:
        q = q.filter(InteractionRecord.state == state)
    if frame_min is not None:
        q = q.filter(InteractionRecord.frame_index >= frame_min)
    if frame_max is not None:
        q = q.filter(InteractionRecord.frame_index <= frame_max)
    if time_min is not None:
        q = q.filter(InteractionRecord.timestamp >= time_min)
    if time_max is not None:
        q = q.filter(InteractionRecord.timestamp <= time_max)
    total = q.count()
    items = (
        q.order_by(InteractionRecord.frame_index)
        .offset((max(1, page) - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return InteractionListOut(total=total, items=[_record_out(r) for r in items])


@router.get("/api/tasks/{task_id}/frames/{frame_index}/interaction", response_model=InteractionOut)
def get_frame_interaction(task_id: int, frame_index: int, db: Session = Depends(get_db)):
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    r = (
        db.query(InteractionRecord)
        .filter(InteractionRecord.task_id == task_id, InteractionRecord.frame_index == frame_index)
        .first()
    )
    if r is None:
        raise HTTPException(404, "该帧没有交互记录（任务可能未关联工单或尚未触发交互分析）")
    return _record_out(r)


@router.get("/api/tasks/{task_id}/interactions/summary", response_model=InteractionSummaryOut)
def interaction_summary(task_id: int, db: Session = Depends(get_db)):
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    order, _cg, _el = _load_binding_context(db, task_id)
    records = (
        db.query(InteractionRecord)
        .filter(InteractionRecord.task_id == task_id)
        .order_by(InteractionRecord.frame_index)
        .all()
    )
    if not records:
        message = "未关联工单，未生成交互记录" if order is None else "尚未生成交互记录（任务未运行或未触发交互分析）"
        return InteractionSummaryOut(
            task_id=task_id,
            care_order_id=order.id if order else None,
            total_frames=0,
            valid_observed_frames=0,
            analyzable_frames=0,
            state_change_count=0,
            states=[],
            reason_counts={},
            message=message,
        )
    return _compute_summary(task_id, order.id if order else None, records)


@router.post("/api/tasks/{task_id}/interactions/analyze", response_model=InteractionSummaryOut)
def analyze_interactions(task_id: int, db: Session = Depends(get_db)):
    """基于已存检测/跟踪数据重算交互结果（不重跑 YOLO），原子替换旧结果。"""
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")

    order, cg_b, el_b = _load_binding_context(db, task_id)
    if order is None:
        raise HTTPException(400, "任务未关联照护工单，无法进行交互分析（NO_CARE_ORDER）")
    if order.status == "CANCELLED":
        raise HTTPException(400, "工单已取消，无法分析")
    if cg_b is None or el_b is None:
        raise HTTPException(400, "身份绑定不完整，无法分析（BINDING_INCOMPLETE）")
    inconsistent = (
        cg_b.person_id != order.caregiver_id or el_b.person_id != order.elder_id
    )
    if inconsistent:
        raise HTTPException(400, "身份绑定与工单指定人员不一致，无法分析（IDENTITY_INCONSISTENT）")

    video = db.get(VideoSource, task.video_source_id)
    if video is None or not (video.width and video.height):
        raise HTTPException(400, "无法获取视频分辨率")

    lock = _get_task_lock(task_id)
    with lock:
        frames = (
            db.query(DetectionFrame.frame_index, DetectionFrame.timestamp)
            .filter(DetectionFrame.task_id == task_id)
            .order_by(DetectionFrame.frame_index)
            .all()
        )
        det_rows = (
            db.query(Detection.frame_index, Detection.track_id, Detection.bbox, Detection.confidence)
            .filter(Detection.task_id == task_id)
            .order_by(Detection.frame_index, Detection.id)
            .all()
        )
        per_frame: dict[int, dict[int, dict]] = {}
        for fi, tid, bb, conf in det_rows:
            if tid is None:
                continue
            per_frame.setdefault(fi, {})[tid] = {"bbox": list(bb), "conf": conf}

        analyzer = InteractionAnalyzer(
            caregiver_track_id=cg_b.track_id,
            elder_track_id=el_b.track_id,
            caregiver_person_id=cg_b.person_id,
            elder_person_id=el_b.person_id,
            bind_state="ok",
        )
        records: list[InteractionRecord] = []
        for fi, ts in frames:
            cg_obs, el_obs = extract_bound_observations(per_frame.get(fi), cg_b.track_id, el_b.track_id)
            outcome = analyzer.update(fi, ts, cg_obs, el_obs, video.width, video.height)
            records.append(
                InteractionRecord(
                    task_id=task_id,
                    care_order_id=order.id,
                    frame_index=fi,
                    timestamp=ts,
                    caregiver_track_id=outcome.caregiver_track_id,
                    elder_track_id=outcome.elder_track_id,
                    caregiver_person_id=outcome.caregiver_person_id,
                    elder_person_id=outcome.elder_person_id,
                    state=outcome.state,
                    raw_state=outcome.raw_state,
                    distance_center=outcome.distance_center,
                    distance_normalized=outcome.distance_normalized,
                    distance_bbox=outcome.distance_bbox,
                    iou=outcome.iou,
                    relative_direction=outcome.relative_direction,
                    confidence=outcome.confidence,
                    is_observed=outcome.is_observed,
                    quality_status=outcome.quality_status,
                    reason=outcome.reason,
                    algorithm_version=settings.interaction_algorithm_version,
                    algorithm_config=json.dumps(settings.interaction_params, ensure_ascii=False),
                )
            )
        # 原子替换：单事务内先删旧后插新，失败自动回滚（不破坏 detection/track 数据）
        try:
            db.query(InteractionRecord).filter(InteractionRecord.task_id == task_id).delete()
            db.add_all(records)
            db.commit()
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            raise HTTPException(500, f"交互重算失败，已回滚：{exc}") from exc

    return _compute_summary(task_id, order.id, records)
