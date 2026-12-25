"""视频检测后台任务：逐帧读取 → YOLO 检测 → ByteTrack 跟踪 → 交互判定 → 结果入库。

支持暂停/继续/停止（通过 threading.Event 控制），异常记录到任务，不导致后端崩溃。
"""
import json
import logging
import threading
import time
from datetime import datetime

from app.constants import REASON_BINDING_INCOMPLETE, REASON_IDENTITY_INCONSISTENT
from app.core.config import settings
from app.db.session import SessionLocal
from app.models import (
    AnalysisTask,
    CareOrder,
    Detection,
    DetectionFrame,
    FrameQuality,
    InteractionRecord,
    TrackIdentityBinding,
    VideoSource,
)
from app.models import PoseFrame
from app.services.detector import person_detector
from app.services.frame_quality import assess_frame, interpolate_untrusted
from app.services.interaction import InteractionAnalyzer, build_unbound_analyzer
from app.services.pose_extractor import PoseResult, pose_extractor
from app.services.tracker import PersonTracker
from app.services.video_source import FileVideoSource

logger = logging.getLogger(__name__)

_BATCH = 20  # 每 N 帧提交一次数据库


def _progress(total: int | None, processed: int) -> float:
    if not total:
        return 0.0
    return round(min(100.0, processed / total * 100.0), 2)


def run_video_detection_task(
    task_id: int,
    stop_evt: threading.Event,
    pause_evt: threading.Event,
) -> None:
    """在后台线程中执行一个视频检测任务。"""
    db = SessionLocal()
    src: FileVideoSource | None = None
    task: AnalysisTask | None = None
    try:
        task = db.get(AnalysisTask, task_id)
        if task is None:
            logger.error("任务不存在: %s", task_id)
            return
        video = db.get(VideoSource, task.video_source_id)
        if video is None:
            raise ValueError("关联的视频不存在")

        person_detector.ensure_loaded()
        task.status = "running"
        task.started_at = datetime.now()
        task.device = person_detector.device
        db.commit()

        src = FileVideoSource(video.path)
        src.open()
        meta = src.metadata()
        task.total_frames = meta.frame_count
        db.commit()

        # 每个视频任务独立跟踪器实例（暂停/继续不重置，任务结束自动释放）
        tracker = PersonTracker(frame_rate=int(meta.fps or 25))

        # 每个视频任务独立交互分析上下文（读工单 + 有效绑定）
        interaction_analyzer: InteractionAnalyzer | None = None
        care_order_id: int | None = None
        order = db.query(CareOrder).filter(CareOrder.task_id == task.id).first()
        if order is not None:
            care_order_id = order.id
            bindings = (
                db.query(TrackIdentityBinding)
                .filter(
                    TrackIdentityBinding.task_id == task.id,
                    TrackIdentityBinding.binding_status == "ACTIVE",
                )
                .all()
            )
            cg_b = next((b for b in bindings if b.role == "CAREGIVER"), None)
            el_b = next((b for b in bindings if b.role == "ELDER"), None)
            inconsistent = (
                (cg_b is not None and cg_b.person_id != order.caregiver_id)
                or (el_b is not None and el_b.person_id != order.elder_id)
            )
            if cg_b is not None and el_b is not None and not inconsistent:
                interaction_analyzer = InteractionAnalyzer(
                    caregiver_track_id=cg_b.track_id,
                    elder_track_id=el_b.track_id,
                    caregiver_person_id=cg_b.person_id,
                    elder_person_id=el_b.person_id,
                    bind_state="ok",
                )
            else:
                reason = REASON_IDENTITY_INCONSISTENT if inconsistent else REASON_BINDING_INCOMPLETE
                interaction_analyzer = build_unbound_analyzer(reason)

        processed = 0
        total_infer_ms = 0.0
        total_persons = 0
        wall_start = time.monotonic()

        while True:
            if stop_evt.is_set():
                task.status = "stopped"
                break
            while pause_evt.is_set():
                if stop_evt.is_set():
                    break
                pause_evt.wait(0.2)

            frame = src.read()
            if frame is None:
                task.status = "success"
                break

            result = person_detector.detect(frame.image)
            processed += 1
            total_infer_ms += result.inference_ms
            total_persons += result.person_count

            # YOLO 检测 → 多目标跟踪（IoU + 外观特征匹配）
            tracked = tracker.update(result, frame.frame_index, frame.timestamp, frame.image)

            db.add(
                DetectionFrame(
                    task_id=task.id,
                    frame_index=frame.frame_index,
                    timestamp=round(frame.timestamp, 3),
                    person_count=result.person_count,
                    track_count=len(tracker.current_ids),
                    inference_ms=result.inference_ms,
                    device=result.device,
                )
            )
            for t in tracked:
                db.add(
                    Detection(
                        task_id=task.id,
                        frame_index=frame.frame_index,
                        track_id=t.track_id,
                        class_name=t.class_name,
                        confidence=t.confidence,
                        bbox=list(t.bbox),
                    )
                )

            # 姿态关键点提取（V1：仅指定护工/老人；目标缺失也保存 missing 记录）
            if interaction_analyzer is not None and interaction_analyzer.valid:
                tracked_map = {t.track_id: t for t in tracked}
                for role, track_id, person_id in (
                    ("CAREGIVER", interaction_analyzer.caregiver_track_id, interaction_analyzer.caregiver_person_id),
                    ("ELDER", interaction_analyzer.elder_track_id, interaction_analyzer.elder_person_id),
                ):
                    det = tracked_map.get(track_id)
                    if det is not None:
                        pose_res = pose_extractor.extract_for_bbox(frame.image, det.bbox)
                    else:
                        pose_res = PoseResult("missing", "TRACK_MISSING", None, None, None)
                    db.add(
                        PoseFrame(
                            task_id=task.id,
                            care_order_id=care_order_id,
                            track_id=track_id,
                            person_id=person_id,
                            role=role,
                            frame_index=frame.frame_index,
                            timestamp=round(frame.timestamp, 3),
                            bbox=list(det.bbox) if det is not None else None,
                            keypoints=pose_res.keypoints,
                            keypoint_valid_mask=pose_res.valid_mask,
                            quality_status=pose_res.quality_status,
                            reason=pose_res.reason,
                            coordinate_space="original",
                            model_version=settings.pose_model_name,
                        )
                    )

            # 低质帧处理：遮挡>50% / 模糊 / 过曝 → 质量分值 + 不可信标记
            all_boxes = [list(t.bbox) for t in tracked]
            bound_boxes = None
            if interaction_analyzer is not None and interaction_analyzer.valid:
                tm_q = {t.track_id: t for t in tracked}
                bb_list = []
                for tid_q in (interaction_analyzer.caregiver_track_id, interaction_analyzer.elder_track_id):
                    dq = tm_q.get(tid_q)
                    if dq is not None:
                        bb_list.append(list(dq.bbox))
                if bb_list:
                    bound_boxes = bb_list
            fq = assess_frame(frame.image, all_boxes, bound_boxes)
            db.add(
                FrameQuality(
                    task_id=task.id,
                    frame_index=frame.frame_index,
                    timestamp=round(frame.timestamp, 3),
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

            # 交互状态判定（仅任务关联工单时执行；无工单任务不生成交互记录）
            if interaction_analyzer is not None:
                cg_obs, el_obs = None, None
                if interaction_analyzer.valid:
                    for t in tracked:
                        if t.track_id == interaction_analyzer.caregiver_track_id:
                            cg_obs = {"bbox": t.bbox, "conf": t.confidence}
                        elif t.track_id == interaction_analyzer.elder_track_id:
                            el_obs = {"bbox": t.bbox, "conf": t.confidence}
                outcome = interaction_analyzer.update(
                    frame.frame_index, frame.timestamp, cg_obs, el_obs, frame.width, frame.height
                )
                db.add(
                    InteractionRecord(
                        task_id=task.id,
                        care_order_id=care_order_id,
                        frame_index=frame.frame_index,
                        timestamp=round(frame.timestamp, 3),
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

            if processed % _BATCH == 0:
                task.processed_frames = processed
                task.progress = _progress(task.total_frames, processed)
                db.commit()

        # 收尾
        task.processed_frames = processed
        task.progress = _progress(task.total_frames, processed)
        task.finished_at = datetime.now()
        db.commit()
        # 对不可信帧用相邻可信帧姿态关键点做插值补全
        try:
            interpolate_untrusted(db, task.id)
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("低质帧插值失败 task=%s", task_id)
        logger.info(
            "任务 %s 结束 status=%s frames=%d persons=%d avg=%.2fms",
            task_id,
            task.status,
            processed,
            total_persons,
            total_infer_ms / processed if processed else 0,
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("视频检测任务 %s 失败", task_id)
        if task is not None:
            task.status = "failed"
            task.error_message = str(exc)[:500]
            task.finished_at = datetime.now()
            db.commit()
    finally:
        if src is not None:
            src.close()
        db.close()
