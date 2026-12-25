"""低质帧处理接口：查询 / 单帧 / 统计 / 配置 / 原子重算+插值。"""
import threading

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.models import (
    AnalysisTask,
    CareOrder,
    Detection,
    FrameQuality,
    TrackIdentityBinding,
    VideoSource,
)
from app.schemas.quality import (
    QualityConfigOut,
    QualityListOut,
    QualityOut,
    QualitySummaryOut,
)
from app.services.frame_quality import assess_frame, interpolate_untrusted
from app.services.video_source import FileVideoSource

router = APIRouter(tags=["quality"])

_locks: dict[int, threading.Lock] = {}
_locks_guard = threading.Lock()


def _get_lock(task_id: int) -> threading.Lock:
    with _locks_guard:
        if task_id not in _locks:
            _locks[task_id] = threading.Lock()
        return _locks[task_id]


def _out(r: FrameQuality) -> QualityOut:
    return QualityOut(
        task_id=r.task_id,
        frame_index=r.frame_index,
        timestamp=r.timestamp,
        quality_score=r.quality_score,
        is_trusted=r.is_trusted,
        reasons=r.reasons or [],
        blur_score=r.blur_score,
        mean_brightness=r.mean_brightness,
        overexposed_ratio=r.overexposed_ratio,
        occlusion_ratio=r.occlusion_ratio,
        interpolated=r.interpolated,
        interpolated_keypoints=r.interpolated_keypoints,
        algorithm_version=r.algorithm_version,
    )


def _summary(task_id: int, rows: list[FrameQuality]) -> QualitySummaryOut:
    if not rows:
        return QualitySummaryOut(
            task_id=task_id, total_frames=0, trusted_frames=0, untrusted_frames=0,
            interpolated_frames=0, avg_quality_score=0.0, reason_counts={},
            message="尚未生成帧质量记录（任务未运行或未触发质量分析）",
        )
    trusted = sum(1 for r in rows if r.is_trusted)
    interp = sum(1 for r in rows if r.interpolated)
    counts: dict[str, int] = {}
    for r in rows:
        for reason in (r.reasons or []):
            counts[reason] = counts.get(reason, 0) + 1
    avg = round(sum(r.quality_score for r in rows) / len(rows), 2)
    return QualitySummaryOut(
        task_id=task_id,
        total_frames=len(rows),
        trusted_frames=trusted,
        untrusted_frames=len(rows) - trusted,
        interpolated_frames=interp,
        avg_quality_score=avg,
        reason_counts=counts,
    )


@router.get("/api/quality/config", response_model=QualityConfigOut)
def quality_config():
    return QualityConfigOut(
        blur_thresh=settings.frame_blur_thresh,
        overexpose_bright=settings.frame_overexpose_bright,
        overexpose_ratio=settings.frame_overexpose_ratio,
        occlusion_ratio=settings.frame_occlusion_ratio,
        algorithm_version=settings.frame_quality_version,
    )


@router.get("/api/tasks/{task_id}/quality", response_model=QualityListOut)
def list_quality(
    task_id: int,
    trusted: bool | None = None,
    page: int = 1,
    page_size: int = 200,
    db: Session = Depends(get_db),
):
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    q = db.query(FrameQuality).filter(FrameQuality.task_id == task_id)
    if trusted is not None:
        q = q.filter(FrameQuality.is_trusted == trusted)
    total = q.count()
    items = (
        q.order_by(FrameQuality.frame_index)
        .offset((max(1, page) - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return QualityListOut(total=total, items=[_out(r) for r in items])


@router.get("/api/tasks/{task_id}/frames/{frame_index}/quality", response_model=QualityOut)
def get_frame_quality(task_id: int, frame_index: int, db: Session = Depends(get_db)):
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    r = (
        db.query(FrameQuality)
        .filter(FrameQuality.task_id == task_id, FrameQuality.frame_index == frame_index)
        .first()
    )
    if r is None:
        raise HTTPException(404, "该帧没有质量记录")
    return _out(r)


@router.get("/api/tasks/{task_id}/quality/summary", response_model=QualitySummaryOut)
def quality_summary(task_id: int, db: Session = Depends(get_db)):
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    rows = (
        db.query(FrameQuality)
        .filter(FrameQuality.task_id == task_id)
        .order_by(FrameQuality.frame_index)
        .all()
    )
    return _summary(task_id, rows)


@router.post("/api/tasks/{task_id}/quality/analyze", response_model=QualitySummaryOut)
def analyze_quality(task_id: int, db: Session = Depends(get_db)):
    """基于已存检测 bbox + 重读视频帧重算帧质量（不重跑 YOLO），原子替换并插值补全。"""
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    video = db.get(VideoSource, task.video_source_id)
    if video is None or video.source_type != "file":
        raise HTTPException(400, "无法获取本地视频文件")

    # 绑定目标（用于遮挡评估；无绑定则用全部检测框）
    order = db.query(CareOrder).filter(CareOrder.task_id == task_id).first()
    bound_tracks: list[int] = []
    if order is not None:
        binds = (
            db.query(TrackIdentityBinding)
            .filter(TrackIdentityBinding.task_id == task_id, TrackIdentityBinding.binding_status == "ACTIVE")
            .all()
        )
        cg_b = next((b for b in binds if b.role == "CAREGIVER"), None)
        el_b = next((b for b in binds if b.role == "ELDER"), None)
        if (
            cg_b is not None and el_b is not None
            and cg_b.person_id == order.caregiver_id and el_b.person_id == order.elder_id
        ):
            bound_tracks = [cg_b.track_id, el_b.track_id]

    lock = _get_lock(task_id)
    with lock:
        det_rows = (
            db.query(Detection.frame_index, Detection.track_id, Detection.bbox)
            .filter(Detection.task_id == task_id)
            .all()
        )
        per_frame: dict[int, list[tuple]] = {}
        for fi, tid, bb in det_rows:
            per_frame.setdefault(fi, []).append((tid, list(bb)))

        rows: list[FrameQuality] = []
        src = FileVideoSource(video.path)
        src.open()
        try:
            while True:
                f = src.read()
                if f is None:
                    break
                items = per_frame.get(f.frame_index, [])
                boxes = [bb for _, bb in items]
                bound_boxes = None
                if bound_tracks:
                    tm = {tid: bb for tid, bb in items}
                    bbs = [tm[t] for t in bound_tracks if t in tm]
                    if bbs:
                        bound_boxes = bbs
                fq = assess_frame(f.image, boxes, bound_boxes)
                rows.append(
                    FrameQuality(
                        task_id=task_id,
                        frame_index=f.frame_index,
                        timestamp=round(f.timestamp, 3),
                        quality_score=fq.quality_score,
                        is_trusted=fq.is_trusted,
                        reasons=fq.reasons,
                        blur_score=fq.blur_score,
                        mean_brightness=fq.mean_brightness,
                        overexposed_ratio=fq.overexposed_ratio,
                        occlusion_ratio=fq.occlusion_ratio,
                        interpolated=False,
                        algorithm_version=settings.frame_quality_version,
                    )
                )
        finally:
            src.close()

        try:
            db.query(FrameQuality).filter(FrameQuality.task_id == task_id).delete()
            db.add_all(rows)
            db.commit()
            interpolate_untrusted(db, task_id)
            db.commit()
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            raise HTTPException(500, f"质量重算失败，已回滚：{exc}") from exc

        merged = (
            db.query(FrameQuality)
            .filter(FrameQuality.task_id == task_id)
            .order_by(FrameQuality.frame_index)
            .all()
        )
        return _summary(task_id, merged)
