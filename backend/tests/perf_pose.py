"""第七阶段 7.1 性能实测（约束4：记录分辨率/FPS/帧数/GPU/模型版本/预热/耗时/FPS/显存峰值）。

用法（backend 目录）：../.venv/Scripts/python.exe tests/perf_pose.py
"""
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import torch  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.models import Detection, DetectionFrame, PoseFrame  # noqa: E402
from app.services.detector import person_detector  # noqa: E402
from app.services.pose_extractor import PoseResult, pose_extractor  # noqa: E402
from app.services.tracker import PersonTracker  # noqa: E402
from app.services.video_source import FileVideoSource  # noqa: E402

VIDEO = Path(__file__).resolve().parents[2] / "storage" / "tmp" / "sintel.mp4"
N = 300


def read_frames(path, n):
    src = FileVideoSource(str(path))
    src.open()
    frames = []
    try:
        while len(frames) < n:
            f = src.read()
            if f is None:
                break
            frames.append(f)
    finally:
        src.close()
    return frames


def main():
    # 视频元数据
    src = FileVideoSource(str(VIDEO))
    src.open()
    meta = src.metadata()
    src.close()
    print("=== 测试环境 ===")
    print(f"测试视频: {VIDEO.name} | 分辨率 {meta.width}x{meta.height} | FPS {meta.fps} | 总帧数 {meta.frame_count}")
    print(f"GPU: {torch.cuda.get_device_name(0)} | VRAM {torch.cuda.get_device_properties(0).total_memory/1024**3:.2f}GB")
    print(f"torch {torch.__version__} | 检测模型 {settings.model_name} | 姿态模型 {settings.pose_model_name}")

    # 模型加载耗时
    t0 = time.perf_counter()
    person_detector.ensure_loaded()
    det_load_ms = (time.perf_counter() - t0) * 1000
    t0 = time.perf_counter()
    pose_extractor.ensure_loaded()
    pose_load_ms = (time.perf_counter() - t0) * 1000
    print(f"\n模型加载(含预热): 检测 {det_load_ms:.0f} ms | 姿态 {pose_load_ms:.0f} ms")

    frames = read_frames(VIDEO, N)
    n = len(frames)
    print(f"实际处理帧数: {n}")

    # 预热
    tracker = PersonTracker(frame_rate=int(meta.fps or 25))
    t0 = time.perf_counter()
    for f in frames[:5]:
        r = person_detector.detect(f.image)
        tracker.update(r, f.frame_index, f.timestamp)
        for d in r.detections[:2]:
            pose_extractor.extract_for_bbox(f.image, d.bbox)
    warmup_ms = (time.perf_counter() - t0) * 1000
    print(f"预热: {warmup_ms:.0f} ms (5 帧)")

    # 1) 原 YOLO + ByteTrack
    tracker = PersonTracker(frame_rate=int(meta.fps or 25))
    boxes_per_frame = []
    t0 = time.perf_counter()
    for f in frames:
        r = person_detector.detect(f.image)
        tracked = tracker.update(r, f.frame_index, f.timestamp)
        boxes_per_frame.append([t.bbox for t in tracked])
    total = time.perf_counter() - t0
    print(f"\n[1] YOLO检测+ByteTrack: 平均 {total/n*1000:.2f} ms/帧 | FPS {n/total:.1f}")

    # 2) 单人 Pose（每帧 1 个目标裁剪）
    t0 = time.perf_counter()
    pose_cnt = 0
    for f, boxes in zip(frames, boxes_per_frame):
        if boxes:
            pose_extractor.extract_for_bbox(f.image, boxes[0])
            pose_cnt += 1
    single_ms = (time.perf_counter() - t0) * 1000
    print(f"[2] 单人Pose(裁剪推理): 共 {pose_cnt} 次 | 平均 {single_ms/pose_cnt:.2f} ms/次 | 端到端 FPS(仅pose) {pose_cnt/(single_ms/1000):.1f}")

    # 3) 双人 Pose（每帧最多 2 个目标裁剪）
    t0 = time.perf_counter()
    pose_cnt = 0
    for f, boxes in zip(frames, boxes_per_frame):
        for b in boxes[:2]:
            pose_extractor.extract_for_bbox(f.image, b)
            pose_cnt += 1
    double_ms = (time.perf_counter() - t0) * 1000
    print(f"[3] 双人Pose(裁剪推理): 共 {pose_cnt} 次 | 平均 {double_ms/pose_cnt:.2f} ms/次 | 端到端 FPS(仅pose) {pose_cnt/(double_ms/1000):.1f}")

    # 4) 数据库批量写入（临时 SQLite，结构与正式一致）
    tmpdb = Path(tempfile.mkdtemp(prefix="dzx_perf_")) / "perf.db"
    engine = create_engine(f"sqlite:///{tmpdb.as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    S = sessionmaker(bind=engine)
    s = S()
    t0 = time.perf_counter()
    for i, f in enumerate(frames):
        s.add(DetectionFrame(task_id=1, frame_index=f.frame_index, timestamp=f.timestamp, person_count=1, track_count=1, inference_ms=1.0, device="cuda:0"))
        s.add(Detection(task_id=1, frame_index=f.frame_index, track_id=1, class_name="person", confidence=0.9, bbox=[1, 2, 3, 4]))
        s.add(Detection(task_id=1, frame_index=f.frame_index, track_id=2, class_name="person", confidence=0.8, bbox=[5, 6, 7, 8]))
        s.add(PoseFrame(task_id=1, track_id=1, person_id=1, role="CAREGIVER", frame_index=f.frame_index, timestamp=f.timestamp, bbox=[1, 2, 3, 4], keypoints=[[1, 2, 0.9]] * 17, keypoint_valid_mask=[1] * 17, quality_status="observed", coordinate_space="original", model_version="yolov8n-pose.pt"))
        s.add(PoseFrame(task_id=1, track_id=2, person_id=2, role="ELDER", frame_index=f.frame_index, timestamp=f.timestamp, bbox=[5, 6, 7, 8], keypoints=[[1, 2, 0.9]] * 17, keypoint_valid_mask=[1] * 17, quality_status="observed", coordinate_space="original", model_version="yolov8n-pose.pt"))
        if (i + 1) % 20 == 0:
            s.commit()
    s.commit()
    db_ms = (time.perf_counter() - t0) * 1000
    s.close()
    engine.dispose()
    import shutil
    shutil.rmtree(tmpdb.parent, ignore_errors=True)
    print(f"[4] 数据库批量写入(每帧5条: 1 frame + 2 det + 2 pose): 平均 {db_ms/n:.2f} ms/帧 | 总 {db_ms:.0f} ms")

    # 5) 完整 worker（检测+跟踪+双人pose+写库）
    torch.cuda.reset_peak_memory_stats()
    tmpdb2 = Path(tempfile.mkdtemp(prefix="dzx_perf2_")) / "perf2.db"
    engine2 = create_engine(f"sqlite:///{tmpdb2.as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine2)
    S2 = sessionmaker(bind=engine2)
    s2 = S2()
    tracker = PersonTracker(frame_rate=int(meta.fps or 25))
    t0 = time.perf_counter()
    for i, f in enumerate(frames):
        r = person_detector.detect(f.image)
        tracked = tracker.update(r, f.frame_index, f.timestamp)
        s2.add(DetectionFrame(task_id=2, frame_index=f.frame_index, timestamp=f.timestamp, person_count=r.person_count, track_count=len(tracker.current_ids), inference_ms=r.inference_ms, device=r.device))
        for t in tracked:
            s2.add(Detection(task_id=2, frame_index=f.frame_index, track_id=t.track_id, class_name=t.class_name, confidence=t.confidence, bbox=list(t.bbox)))
            if t.track_id is not None:
                s2.add(PoseFrame(task_id=2, track_id=t.track_id, person_id=None, role=None, frame_index=f.frame_index, timestamp=f.timestamp, bbox=list(t.bbox), keypoints=None, keypoint_valid_mask=None, quality_status="missing", coordinate_space="original", model_version=settings.pose_model_name))
        for t in tracked[:2]:
            pose_extractor.extract_for_bbox(f.image, t.bbox)
        if (i + 1) % 20 == 0:
            s2.commit()
    s2.commit()
    worker_total = time.perf_counter() - t0
    vram_peak = torch.cuda.max_memory_allocated() / 1024 ** 2
    s2.close()
    engine2.dispose()
    shutil.rmtree(tmpdb2.parent, ignore_errors=True)
    print(f"[5] 完整worker(检测+跟踪+双人pose+写库): 平均 {worker_total/n*1000:.2f} ms/帧 | 实际FPS {n/worker_total:.1f} | GPU显存峰值 {vram_peak:.0f} MB")


if __name__ == "__main__":
    main()
