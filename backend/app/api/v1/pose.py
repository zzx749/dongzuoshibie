"""姿态关键点接口：查询 / 单帧双人 / 配置 / 重提取（幂等原子替换）。"""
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
    PoseFrame,
    TrackIdentityBinding,
    VideoSource,
)
from app.schemas.pose import (
    PoseAnalyzeOut,
    PoseConfigOut,
    PoseFramePairOut,
    PoseListOut,
    PoseOut,
)
from app.services.pose_extractor import PoseResult, pose_extractor
from app.services.video_source import FileVideoSource

router = APIRouter(tags=["pose"])

_analyze_locks: dict[int, threading.Lock] = {}
_analyze_locks_guard = threading.Lock()


def _get_task_lock(task_id: int) -> threading.Lock:
    with _analyze_locks_guard:
        if task_id not in _analyze_locks:
            _analyze_locks[task_id] = threading.Lock()
        return _analyze_locks[task_id]


def _pose_out(r: PoseFrame) -> PoseOut:
    return PoseOut(
        task_id=r.task_id,
        care_order_id=r.care_order_id,
        track_id=r.track_id,
        person_id=r.person_id,
        role=r.role,
        frame_index=r.frame_index,
        timestamp=r.timestamp,
        bbox=r.bbox,
        keypoints=r.keypoints,
        keypoint_valid_mask=r.keypoint_valid_mask,
        quality_status=r.quality_status,
        reason=r.reason,
        coordinate_space=r.coordinate_space,
        model_version=r.model_version,
    )


def _load_binding_context(db: Session, task_id: int):
    order = db.query(CareOrder).filter(CareOrder.task_id == task_id).first()
    bindings = (
        db.query(TrackIdentityBinding)
        .filter(TrackIdentityBinding.task_id == task_id, TrackIdentityBinding.binding_status == "ACTIVE")
        .all()
    )
    cg_b = next((b for b in bindings if b.role == "CAREGIVER"), None)
    el_b = next((b for b in bindings if b.role == "ELDER"), None)
    return order, cg_b, el_b


@router.get("/api/pose/config", response_model=PoseConfigOut)
def pose_config():
    return PoseConfigOut(
        model_name=settings.pose_model_name,
        model_exists=settings.pose_model_path().exists(),
        loaded=pose_extractor.is_loaded,
        device=pose_extractor.device,
        gpu_name=pose_extractor.status()["gpu_name"],
        half=pose_extractor.status()["half"],
        crop_expand=settings.pose_crop_expand,
        min_box=settings.pose_min_box,
        match_iou=settings.pose_match_iou,
        keypoint_conf_thresh=settings.pose_keypoint_conf_thresh,
        load_error=pose_extractor.status()["load_error"],
    )


@router.get("/api/tasks/{task_id}/pose", response_model=PoseListOut)
def list_pose(
    task_id: int,
    track_id: int | None = None,
    role: str | None = None,
    quality_status: str | None = None,
    frame_min: int | None = None,
    frame_max: int | None = None,
    page: int = 1,
    page_size: int = 200,
    db: Session = Depends(get_db),
):
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    q = db.query(PoseFrame).filter(PoseFrame.task_id == task_id)
    if track_id is not None:
        q = q.filter(PoseFrame.track_id == track_id)
    if role:
        q = q.filter(PoseFrame.role == role)
    if quality_status:
        q = q.filter(PoseFrame.quality_status == quality_status)
    if frame_min is not None:
        q = q.filter(PoseFrame.frame_index >= frame_min)
    if frame_max is not None:
        q = q.filter(PoseFrame.frame_index <= frame_max)
    total = q.count()
    items = (
        q.order_by(PoseFrame.frame_index, PoseFrame.role)
        .offset((max(1, page) - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return PoseListOut(total=total, items=[_pose_out(r) for r in items])


@router.get("/api/tasks/{task_id}/frames/{frame_index}/pose", response_model=PoseFramePairOut)
def get_frame_pose(task_id: int, frame_index: int, db: Session = Depends(get_db)):
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    rows = (
        db.query(PoseFrame)
        .filter(PoseFrame.task_id == task_id, PoseFrame.frame_index == frame_index)
        .all()
    )
    if not rows:
        raise HTTPException(404, "该帧没有姿态记录（任务未关联工单、未绑定身份或未提取姿态）")
    cg = next((r for r in rows if r.role == "CAREGIVER"), None)
    el = next((r for r in rows if r.role == "ELDER"), None)
    ts = rows[0].timestamp
    return PoseFramePairOut(
        frame_index=frame_index,
        timestamp=ts,
        caregiver=_pose_out(cg) if cg else None,
        elder=_pose_out(el) if el else None,
    )


@router.post("/api/tasks/{task_id}/pose/analyze", response_model=PoseAnalyzeOut)
def analyze_pose(task_id: int, db: Session = Depends(get_db)):
    """基于已存检测 bbox + 重读视频帧重提取姿态（不重跑 YOLO 检测），原子替换。"""
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    order, cg_b, el_b = _load_binding_context(db, task_id)
    if order is None:
        raise HTTPException(400, "任务未关联照护工单（NO_CARE_ORDER）")
    if order.status == "CANCELLED":
        raise HTTPException(400, "工单已取消")
    if cg_b is None or el_b is None:
        raise HTTPException(400, "身份绑定不完整（BINDING_INCOMPLETE）")
    if cg_b.person_id != order.caregiver_id or el_b.person_id != order.elder_id:
        raise HTTPException(400, "身份绑定与工单指定人员不一致（IDENTITY_INCONSISTENT）")

    video = db.get(VideoSource, task.video_source_id)
    if video is None or video.source_type != "file":
        raise HTTPException(400, "无法获取本地视频文件")

    lock = _get_task_lock(task_id)
    with lock:
        # 已存检测 bbox：frame_index → {track_id: bbox}
        det_rows = (
            db.query(Detection.frame_index, Detection.track_id, Detection.bbox)
            .filter(Detection.task_id == task_id, Detection.track_id.isnot(None))
            .all()
        )
        per_frame: dict[int, dict[int, list]] = {}
        for fi, tid, bb in det_rows:
            per_frame.setdefault(fi, {})[tid] = list(bb)

        records: list[PoseFrame] = []
        src = FileVideoSource(video.path)
        src.open()
        try:
            while True:
                f = src.read()
                if f is None:
                    break
                fm = per_frame.get(f.frame_index, {})
                for role, b, pid in (
                    ("CAREGIVER", cg_b, cg_b.person_id),
                    ("ELDER", el_b, el_b.person_id),
                ):
                    bb = fm.get(b.track_id)
                    if bb is None:
                        pose_res = PoseResult("missing", "TRACK_MISSING", None, None, None)
                        bbox = None
                    else:
                        pose_res = pose_extractor.extract_for_bbox(f.image, bb)
                        bbox = list(bb)
                    records.append(
                        PoseFrame(
                            task_id=task_id,
                            care_order_id=order.id,
                            track_id=b.track_id,
                            person_id=pid,
                            role=role,
                            frame_index=f.frame_index,
                            timestamp=round(f.timestamp, 3),
                            bbox=bbox,
                            keypoints=pose_res.keypoints,
                            keypoint_valid_mask=pose_res.valid_mask,
                            quality_status=pose_res.quality_status,
                            reason=pose_res.reason,
                            coordinate_space="original",
                            model_version=settings.pose_model_name,
                        )
                    )
        finally:
            src.close()

        try:
            db.query(PoseFrame).filter(PoseFrame.task_id == task_id).delete()
            db.add_all(records)
            db.commit()
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            raise HTTPException(500, f"姿态重提取失败，已回滚：{exc}") from exc

    observed = sum(1 for r in records if r.quality_status == "observed")
    low = sum(1 for r in records if r.quality_status == "low_confidence")
    missing = sum(1 for r in records if r.quality_status == "missing")
    invalid = sum(1 for r in records if r.quality_status == "invalid")
    return PoseAnalyzeOut(
        task_id=task_id,
        care_order_id=order.id,
        total_records=len(records),
        observed=observed,
        low_confidence=low,
        missing=missing,
        invalid=invalid,
    )
