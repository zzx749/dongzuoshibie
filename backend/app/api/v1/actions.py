"""护理动作分类接口（7.3）：配置 / 事件列表 / 统计 / 交互触发的分析。

没有经过真实标注数据训练的模型时，analyze 明确返回 MODEL_NOT_TRAINED，不输出任何虚假动作结果。
"""
import threading
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.models import (
    ActionEvent,
    AnalysisTask,
    CareOrder,
    FrameQuality,
    InteractionRecord,
    PoseFrame,
    TrackIdentityBinding,
)
from app.schemas.action import (
    ActionClassStat,
    ActionConfigOut,
    ActionEventOut,
    ActionListOut,
    ActionSummaryOut,
)
from app.services.action_classifier import ACTION_CLASSES, ACTION_LABELS, action_classifier  # noqa: F401
from app.services.action_features import extract_frame_features, resample_sequence

router = APIRouter(tags=["actions"])
_locks: dict[int, threading.Lock] = {}
_guard = threading.Lock()


def _lock(task_id: int) -> threading.Lock:
    with _guard:
        if task_id not in _locks:
            _locks[task_id] = threading.Lock()
        return _locks[task_id]


def _out(e: ActionEvent) -> ActionEventOut:
    return ActionEventOut(
        id=e.id, task_id=e.task_id, care_order_id=e.care_order_id,
        actor_track_id=e.actor_track_id, actor_person_id=e.actor_person_id, actor_role=e.actor_role,
        target_track_id=e.target_track_id, target_person_id=e.target_person_id, target_role=e.target_role,
        action_class=e.action_class, confidence=e.confidence,
        start_frame=e.start_frame, end_frame=e.end_frame, start_time=e.start_time, end_time=e.end_time,
        trigger_state=e.trigger_state, model_version=e.model_version, dataset_version=e.dataset_version,
    )


@router.get("/api/actions/config", response_model=ActionConfigOut)
def action_config():
    st = action_classifier.status()
    return ActionConfigOut(
        available=st["available"],
        prototype=st["prototype"],
        classes=st["classes"],
        labels=st["labels"],
        model_version=st["model_version"],
        dataset_version=st["dataset_version"],
        arch=st["arch"],
        conf_threshold=settings.action_conf_threshold,
        window_sec=settings.action_window_sec,
        step_sec=settings.action_step_sec,
        frames=settings.action_frames,
        trigger_states=settings.action_trigger_states,
        message=st["message"],
    )


@router.get("/api/tasks/{task_id}/actions", response_model=ActionListOut)
def list_actions(task_id: int, action_class: str | None = None, db: Session = Depends(get_db)):
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    q = db.query(ActionEvent).filter(ActionEvent.task_id == task_id)
    if action_class:
        q = q.filter(ActionEvent.action_class == action_class)
    rows = q.order_by(ActionEvent.start_frame).all()
    return ActionListOut(total=len(rows), items=[_out(e) for e in rows])


@router.get("/api/tasks/{task_id}/actions/summary", response_model=ActionSummaryOut)
def action_summary(task_id: int, db: Session = Depends(get_db)):
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    rows = db.query(ActionEvent).filter(ActionEvent.task_id == task_id).all()
    if not rows:
        msg = None if action_classifier.is_available else "动作分类模型尚未训练，暂无动作识别结果"
        return ActionSummaryOut(task_id=task_id, total_events=0, classes=[], message=msg)
    agg: dict[str, list] = defaultdict(lambda: [0, 0.0])
    for e in rows:
        agg[e.action_class][0] += 1
        agg[e.action_class][1] += max(0.0, e.end_time - e.start_time)
    return ActionSummaryOut(
        task_id=task_id,
        total_events=len(rows),
        classes=[ActionClassStat(action_class=k, count=v[0], duration=round(v[1], 3)) for k, v in agg.items()],
    )


def _binding_context(db: Session, task_id: int):
    order = db.query(CareOrder).filter(CareOrder.task_id == task_id).first()
    binds = (
        db.query(TrackIdentityBinding)
        .filter(TrackIdentityBinding.task_id == task_id, TrackIdentityBinding.binding_status == "ACTIVE")
        .all()
    )
    cg = next((b for b in binds if b.role == "CAREGIVER"), None)
    el = next((b for b in binds if b.role == "ELDER"), None)
    return order, cg, el


@router.post("/api/tasks/{task_id}/actions/analyze", response_model=ActionSummaryOut)
def analyze_actions(task_id: int, db: Session = Depends(get_db)):
    """交互状态触发动作识别（仅当存在真实训练模型时执行）。"""
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    if not action_classifier.is_available:
        raise HTTPException(400, "MODEL_NOT_TRAINED：动作分类模型尚未训练（需真实标注数据训练与验证），不能输出动作识别结果")

    order, cg, el = _binding_context(db, task_id)
    if order is None or cg is None or el is None:
        raise HTTPException(400, "缺少工单或完整身份绑定（BINDING_INCOMPLETE）")
    if cg.person_id != order.caregiver_id or el.person_id != order.elder_id:
        raise HTTPException(400, "身份绑定与工单指定人员不一致（IDENTITY_INCONSISTENT）")

    inters = (
        db.query(InteractionRecord)
        .filter(InteractionRecord.task_id == task_id)
        .order_by(InteractionRecord.frame_index)
        .all()
    )
    if not inters:
        raise HTTPException(400, "缺少交互状态记录，请先执行交互分析（INTERACTION_NOT_AVAILABLE）")

    poses = db.query(PoseFrame).filter(PoseFrame.task_id == task_id).all()
    cg_pose = {p.frame_index: p for p in poses if p.role == "CAREGIVER"}
    el_pose = {p.frame_index: p for p in poses if p.role == "ELDER"}
    # 低质帧过滤：质量分值不可信的帧不参与动作特征（供下游过滤）
    untrusted = {
        fi for (fi,) in db.query(FrameQuality.frame_index)
        .filter(FrameQuality.task_id == task_id, FrameQuality.is_trusted.is_(False))
        .all()
    }

    trigger = set(settings.action_trigger_states)
    # 交互状态触发的连续窗口（两方均观测且状态属于触发状态）
    runs: list[list[InteractionRecord]] = []
    cur: list[InteractionRecord] = []
    for r in inters:
        active = r.is_observed and r.state in trigger
        if active:
            if cur and r.frame_index != cur[-1].frame_index + 1:
                runs.append(cur)
                cur = []
            cur.append(r)
        else:
            if cur:
                runs.append(cur)
                cur = []
    if cur:
        runs.append(cur)

    win = settings.action_window_sec
    step = settings.action_step_sec
    n_frames = settings.action_frames
    events: list[ActionEvent] = []
    for run in runs:
        t_start = run[0].timestamp
        t_end = run[-1].timestamp
        t0 = t_start
        while t0 + win <= t_end + 1e-6:
            t1 = t0 + win
            times, feats = [], []
            for r in run:
                if r.timestamp < t0 - 1e-6 or r.timestamp > t1 + 1e-6:
                    continue
                if r.frame_index in untrusted:
                    continue
                cp, ep = cg_pose.get(r.frame_index), el_pose.get(r.frame_index)
                if cp is None or ep is None or not cp.keypoints or not ep.keypoints:
                    continue
                if cp.quality_status not in ("observed", "low_confidence") or ep.quality_status not in ("observed", "low_confidence"):
                    continue
                times.append(r.timestamp)
                feats.append(extract_frame_features(cp.keypoints, cp.keypoint_valid_mask, ep.keypoints, ep.keypoint_valid_mask))
            if len(times) >= 3:
                seq = resample_sequence(times, feats, t0, t1, n_frames)
                label, conf, probs = action_classifier.predict(seq, settings.action_conf_threshold)
                if label != "UNKNOWN":
                    frames_in = [r for r in run if t0 <= r.timestamp <= t1]
                    events.append(
                        ActionEvent(
                            task_id=task_id, care_order_id=order.id,
                            actor_track_id=cg.track_id, actor_person_id=cg.person_id, actor_role="CAREGIVER",
                            target_track_id=el.track_id, target_person_id=el.person_id, target_role="ELDER",
                            action_class=label, confidence=conf,
                            start_frame=frames_in[0].frame_index, end_frame=frames_in[-1].frame_index,
                            start_time=round(t0, 3), end_time=round(t1, 3),
                            trigger_state=run[0].state,
                            model_version=action_classifier.status()["model_version"],
                            dataset_version=action_classifier.status()["dataset_version"],
                            extra={"probs": probs},
                        )
                    )
            t0 += step

    try:
        db.query(ActionEvent).filter(ActionEvent.task_id == task_id).delete()
        db.add_all(events)
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        raise HTTPException(500, f"动作分析失败，已回滚：{exc}") from exc

    return action_summary(task_id, db)
