"""分析任务接口：创建视频检测任务、状态、逐帧结果、轨迹查询、暂停/继续/停止。"""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import AnalysisTask, CareOrder, CareOrderLog, Detection, DetectionFrame, VideoSource
from app.schemas.analysis_task import AnalysisTaskOut, TaskDetectIn
from app.schemas.detection import DetectionOut, DetectionFrameOut
from app.schemas.track import FrameTrackOut, TrackStatsOut, TrajectoryPointOut
from app.workers.task_manager import detection_task_manager

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


@router.get("", response_model=list[AnalysisTaskOut])
def list_tasks(db: Session = Depends(get_db)):
    """任务列表。"""
    return db.query(AnalysisTask).order_by(AnalysisTask.id.desc()).limit(100).all()


@router.post("/detect", response_model=AnalysisTaskOut)
def create_detect_task(body: TaskDetectIn, db: Session = Depends(get_db)):
    """创建并启动视频检测任务（后台执行）；可选关联照护工单。"""
    vs = db.get(VideoSource, body.video_source_id)
    if vs is None:
        raise HTTPException(404, "视频不存在")
    if vs.source_type != "file":
        raise HTTPException(400, "视频检测任务仅支持本地文件视频")

    order: CareOrder | None = None
    if body.care_order_id:
        order = db.get(CareOrder, body.care_order_id)
        if order is None:
            raise HTTPException(404, "工单不存在")
        if order.status == "CANCELLED":
            raise HTTPException(400, "工单已取消，不能创建任务")
        if order.video_id and order.video_id != vs.id:
            raise HTTPException(400, f"所选视频与工单 {order.order_code} 关联的视频不一致")

    task = AnalysisTask(video_source_id=vs.id, status="pending", progress=0.0)
    db.add(task)
    db.commit()
    db.refresh(task)

    if order is not None:
        order.task_id = task.id
        order.status = "ANALYZING"
        db.add(CareOrderLog(order_id=order.id, change_desc=f"创建分析任务 #{task.id}，进入分析"))
        db.commit()

    detection_task_manager.start(task.id)
    return task


@router.get("/{task_id}", response_model=AnalysisTaskOut)
def get_task(task_id: int, db: Session = Depends(get_db)):
    """任务状态与进度。"""
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    return task


@router.get("/{task_id}/detections", response_model=list[DetectionFrameOut])
def get_task_detections(
    task_id: int,
    limit: int = 10000,
    offset: int = 0,
    db: Session = Depends(get_db),
):
    """逐帧检测结果（帧级汇总 + 各检测框）。"""
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    frames = (
        db.query(DetectionFrame)
        .filter(DetectionFrame.task_id == task_id)
        .order_by(DetectionFrame.frame_index)
        .offset(offset)
        .limit(limit)
        .all()
    )
    indices = [f.frame_index for f in frames]
    dets_map: dict[int, list[DetectionOut]] = {}
    if indices:
        rows = (
            db.query(Detection)
            .filter(Detection.task_id == task_id, Detection.frame_index.in_(indices))
            .order_by(Detection.frame_index, Detection.id)
            .all()
        )
        for r in rows:
            dets_map.setdefault(r.frame_index, []).append(
                DetectionOut(
                    class_id=0,
                    class_name=r.class_name,
                    confidence=r.confidence,
                    bbox=r.bbox,
                    track_id=r.track_id,
                )
            )
    return [
        DetectionFrameOut(
            task_id=f.task_id,
            frame_index=f.frame_index,
            timestamp=f.timestamp,
            person_count=f.person_count,
            track_count=f.track_count,
            inference_ms=f.inference_ms,
            device=f.device,
            detections=dets_map.get(f.frame_index, []),
        )
        for f in frames
    ]


@router.get("/{task_id}/tracks", response_model=list[TrackStatsOut])
def get_task_tracks(task_id: int, db: Session = Depends(get_db)):
    """任务中所有跟踪人员统计（track_id / 首尾帧 / 帧数 / 最高置信度）。"""
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    rows = (
        db.query(
            Detection.track_id,
            func.min(Detection.frame_index),
            func.max(Detection.frame_index),
            func.count(Detection.id),
            func.max(Detection.confidence),
        )
        .filter(Detection.task_id == task_id, Detection.track_id.isnot(None))
        .group_by(Detection.track_id)
        .order_by(Detection.track_id)
        .all()
    )
    frames = (
        db.query(DetectionFrame.frame_index, DetectionFrame.timestamp)
        .filter(DetectionFrame.task_id == task_id)
        .all()
    )
    ts = {fi: t for fi, t in frames}
    return [
        TrackStatsOut(
            track_id=r[0],
            first_frame=r[1],
            last_frame=r[2],
            frame_count=r[3],
            max_confidence=round(r[4], 4),
            first_timestamp=ts.get(r[1]),
            last_timestamp=ts.get(r[2]),
        )
        for r in rows
    ]


@router.get("/{task_id}/tracks/{track_id}", response_model=list[TrajectoryPointOut])
def get_track_trajectory(task_id: int, track_id: int, db: Session = Depends(get_db)):
    """单个人员的完整轨迹（帧号 / 时间戳 / 置信度 / 框坐标）。"""
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    rows = (
        db.query(Detection)
        .filter(Detection.task_id == task_id, Detection.track_id == track_id)
        .order_by(Detection.frame_index, Detection.id)
        .all()
    )
    frames = (
        db.query(DetectionFrame.frame_index, DetectionFrame.timestamp)
        .filter(DetectionFrame.task_id == task_id)
        .all()
    )
    ts = {fi: t for fi, t in frames}
    return [
        TrajectoryPointOut(
            frame_index=r.frame_index,
            timestamp=ts.get(r.frame_index, 0.0),
            confidence=r.confidence,
            bbox=r.bbox,
        )
        for r in rows
    ]


@router.get("/{task_id}/frames/{frame_index}/tracks", response_model=list[FrameTrackOut])
def get_frame_tracks(task_id: int, frame_index: int, db: Session = Depends(get_db)):
    """当前帧所有可见的跟踪人员。"""
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    rows = (
        db.query(Detection)
        .filter(
            Detection.task_id == task_id,
            Detection.frame_index == frame_index,
            Detection.track_id.isnot(None),
        )
        .order_by(Detection.track_id)
        .all()
    )
    return [
        FrameTrackOut(track_id=r.track_id, class_name=r.class_name, confidence=r.confidence, bbox=r.bbox)
        for r in rows
    ]


@router.post("/{task_id}/pause", response_model=AnalysisTaskOut)
def pause_task(task_id: int, db: Session = Depends(get_db)):
    """暂停任务。"""
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    if task.status != "running":
        raise HTTPException(400, f"当前状态 {task.status} 无法暂停")
    if not detection_task_manager.pause(task.id):
        raise HTTPException(400, "任务不在运行中")
    task.status = "paused"
    db.commit()
    db.refresh(task)
    return task


@router.post("/{task_id}/resume", response_model=AnalysisTaskOut)
def resume_task(task_id: int, db: Session = Depends(get_db)):
    """继续任务。"""
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    if task.status != "paused":
        raise HTTPException(400, f"当前状态 {task.status} 无法继续")
    detection_task_manager.resume(task.id)
    task.status = "running"
    db.commit()
    db.refresh(task)
    return task


@router.post("/{task_id}/stop", response_model=AnalysisTaskOut)
def stop_task(task_id: int, db: Session = Depends(get_db)):
    """停止任务并释放资源。"""
    detection_task_manager.stop(task_id)
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    if task.status in ("pending", "running", "paused"):
        task.status = "stopped"
        task.finished_at = datetime.now()
        db.commit()
        db.refresh(task)
    return task
