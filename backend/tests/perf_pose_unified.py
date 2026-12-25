"""第七阶段 7.1 统一口径性能实测。

同一视频 / 同一批 300 帧 / 同一预热条件下，分别测量：
  1) 视频解码
  2) YOLO 检测（仅检测）
  3) ByteTrack 跟踪（仅跟踪）
  4) 双人 Pose（仅姿态，裁剪推理）
  5) 数据库批量写入
  6) 完整 worker（解码+检测+跟踪+双人姿态+写库）
所有结论均为实测；不修改/美化结果。

用法（backend 目录）：../.venv/Scripts/python.exe tests/perf_pose_unified.py
"""
import shutil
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
from app.services.pose_extractor import pose_extractor  # noqa: E402
from app.services.tracker import PersonTracker  # noqa: E402
from app.services.video_source import FileVideoSource  # noqa: E402

VIDEO = Path(__file__).resolve().parents[2] / "storage" / "tmp" / "sintel.mp4"
N = 300
DB_BATCH = 20


def db_setup():
    tmp = Path(tempfile.mkdtemp(prefix="dzx_perf_")) / "perf.db"
    engine = create_engine(f"sqlite:///{tmp.as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    return tmp, engine, sessionmaker(bind=engine)


def db_teardown(tmp, engine):
    engine.dispose()
    shutil.rmtree(tmp.parent, ignore_errors=True)


def main():
    src = FileVideoSource(str(VIDEO))
    src.open()
    meta = src.metadata()
    src.close()
    print("=== 测试环境 ===")
    print(f"测试视频: {VIDEO.name} | 分辨率 {meta.width}x{meta.height} | FPS {meta.fps} | 总帧数 {meta.frame_count} | 实测帧数 {N}")
    print(f"GPU: {torch.cuda.get_device_name(0)} | VRAM {torch.cuda.get_device_properties(0).total_memory / 1024 ** 3:.2f}GB")
    print(f"torch {torch.__version__} | 检测模型 {settings.model_name} | 姿态模型 {settings.pose_model_name}")

    # 模型加载
    t0 = time.perf_counter()
    person_detector.ensure_loaded()
    det_load = (time.perf_counter() - t0) * 1000
    t0 = time.perf_counter()
    pose_extractor.ensure_loaded()
    pose_load = (time.perf_counter() - t0) * 1000
    print(f"模型加载(含预热): 检测 {det_load:.0f} ms | 姿态 {pose_load:.0f} ms")

    # 统一预热：5 帧，检测+跟踪+双人姿态+（临时库）写库
    print("预热: 5 帧 det+track+pose(2)+db")
    warm = []
    s0 = FileVideoSource(str(VIDEO))
    s0.open()
    for _ in range(5):
        warm.append(s0.read())
    s0.close()
    t0 = time.perf_counter()
    tr = PersonTracker(frame_rate=int(meta.fps or 25))
    for f in warm:
        r = person_detector.detect(f.image)
        tracked = tr.update(r, f.frame_index, f.timestamp)
        for t in tracked[:2]:
            pose_extractor.extract_for_bbox(f.image, t.bbox)
    warmup_ms = (time.perf_counter() - t0) * 1000
    print(f"预热耗时: {warmup_ms:.0f} ms (5 帧)")

    # 1) 视频解码
    s = FileVideoSource(str(VIDEO))
    s.open()
    t0 = time.perf_counter()
    frames = []
    while len(frames) < N:
        f = s.read()
        if f is None:
            break
        frames.append(f)
    decode_s = time.perf_counter() - t0
    s.close()
    n = len(frames)
    print(f"\n[1] 视频解码: {decode_s*1000:.0f} ms / {n} 帧 | 平均 {decode_s/n*1000:.2f} ms/帧 | FPS {n/decode_s:.1f}")

    # 2) 检测（仅检测）
    det_results = []
    t0 = time.perf_counter()
    for f in frames:
        det_results.append(person_detector.detect(f.image))
    det_s = time.perf_counter() - t0
    print(f"[2] YOLO检测(仅): 平均 {det_s/n*1000:.2f} ms/帧 | FPS {n/det_s:.1f}")

    # 3) 跟踪（仅跟踪，喂入上面已计算的检测结果）
    tr2 = PersonTracker(frame_rate=int(meta.fps or 25))
    t0 = time.perf_counter()
    for f, r in zip(frames, det_results):
        tr2.update(r, f.frame_index, f.timestamp)
    trk_s = time.perf_counter() - t0
    print(f"[3] ByteTrack跟踪(仅): 平均 {trk_s/n*1000:.2f} ms/帧 | FPS {n/trk_s:.1f}")

    # 4) 双人 Pose（仅姿态：每帧取前 2 个检测框裁剪推理）
    pose_ops = 0
    t0 = time.perf_counter()
    for f, r in zip(frames, det_results):
        for d in r.detections[:2]:
            pose_extractor.extract_for_bbox(f.image, d.bbox)
            pose_ops += 1
    pose_s = time.perf_counter() - t0
    print(f"[4] 双人Pose(仅姿态): {pose_ops} 次 / {n} 帧 | 平均 {pose_s/pose_ops*1000:.2f} ms/次 | 平均 {pose_s/n*1000:.2f} ms/帧 | FPS {n/pose_s:.1f}")

    # 5) DB 写入（仅写库：每帧 1 frame + 2 det + 2 pose）
    tmp, eng, S = db_setup()
    sess = S()
    t0 = time.perf_counter()
    for i, f in enumerate(frames):
        sess.add(DetectionFrame(task_id=1, frame_index=f.frame_index, timestamp=f.timestamp, person_count=1, track_count=1, inference_ms=1.0, device="cuda:0"))
        sess.add(Detection(task_id=1, frame_index=f.frame_index, track_id=1, class_name="person", confidence=0.9, bbox=[1, 2, 3, 4]))
        sess.add(Detection(task_id=1, frame_index=f.frame_index, track_id=2, class_name="person", confidence=0.8, bbox=[5, 6, 7, 8]))
        sess.add(PoseFrame(task_id=1, track_id=1, person_id=1, role="CAREGIVER", frame_index=f.frame_index, timestamp=f.timestamp, bbox=[1, 2, 3, 4], keypoints=[[1, 2, 0.9]] * 17, keypoint_valid_mask=[1] * 17, quality_status="observed", coordinate_space="original", model_version=settings.pose_model_name))
        sess.add(PoseFrame(task_id=1, track_id=2, person_id=2, role="ELDER", frame_index=f.frame_index, timestamp=f.timestamp, bbox=[5, 6, 7, 8], keypoints=[[1, 2, 0.9]] * 17, keypoint_valid_mask=[1] * 17, quality_status="observed", coordinate_space="original", model_version=settings.pose_model_name))
        if (i + 1) % DB_BATCH == 0:
            sess.commit()
    sess.commit()
    db_s = time.perf_counter() - t0
    sess.close()
    db_teardown(tmp, eng)
    print(f"[5] DB写入(仅): 平均 {db_s/n*1000:.2f} ms/帧 | FPS {n/db_s:.1f}")

    # 6) 完整 worker（解码+检测+跟踪+双人姿态+写库，同一循环）
    print("\n[6] 完整 worker（解码+检测+跟踪+双人姿态+写库）")
    tmp, eng, S = db_setup()
    sess = S()
    torch.cuda.reset_peak_memory_stats()
    tr3 = PersonTracker(frame_rate=int(meta.fps or 25))
    s = FileVideoSource(str(VIDEO))
    s.open()
    t0 = time.perf_counter()
    processed = 0
    while processed < N:
        f = s.read()  # 解码
        if f is None:
            break
        r = person_detector.detect(f.image)  # 检测
        tracked = tr3.update(r, f.frame_index, f.timestamp)  # 跟踪
        sess.add(DetectionFrame(task_id=2, frame_index=f.frame_index, timestamp=f.timestamp, person_count=r.person_count, track_count=len(tr3.current_ids), inference_ms=r.inference_ms, device=r.device))
        for t in tracked:
            sess.add(Detection(task_id=2, frame_index=f.frame_index, track_id=t.track_id, class_name=t.class_name, confidence=t.confidence, bbox=list(t.bbox)))
        for t in tracked[:2]:
            pose_extractor.extract_for_bbox(f.image, t.bbox)  # 双人姿态
            if t.track_id is not None:
                sess.add(PoseFrame(task_id=2, track_id=t.track_id, person_id=None, role=None, frame_index=f.frame_index, timestamp=f.timestamp, bbox=list(t.bbox), keypoints=None, keypoint_valid_mask=None, quality_status="missing", coordinate_space="original", model_version=settings.pose_model_name))
        if (processed + 1) % DB_BATCH == 0:
            sess.commit()
        processed += 1
    sess.commit()
    full_s = time.perf_counter() - t0
    vram_peak = torch.cuda.max_memory_allocated() / 1024 ** 2
    s.close()
    sess.close()
    db_teardown(tmp, eng)
    print(f"实际处理帧数 {processed} | 总耗时 {full_s:.3f} s | 平均 {full_s/processed*1000:.2f} ms/帧 | FPS {processed/full_s:.1f} | GPU显存峰值 {vram_peak:.0f} MB")

    # 分项之和对照
    decode_ms = decode_s / n * 1000
    det_ms = det_s / n * 1000
    trk_ms = trk_s / n * 1000
    pose_ms = pose_s / n * 1000
    db_ms = db_s / n * 1000
    sum_ms = decode_ms + det_ms + trk_ms + pose_ms + db_ms
    print("\n=== 口径说明 ===")
    print(f"分项(按帧均摊)之和: {sum_ms:.2f} ms/帧 = 解码{decode_ms:.2f}+检测{det_ms:.2f}+跟踪{trk_ms:.2f}+双人姿态{pose_ms:.2f}+DB{db_ms:.2f}")
    print(f"完整 worker: {full_s/processed*1000:.2f} ms/帧；两者差异来自各自独立计时重复计入的固定开销/缓存命中，不强行相加或对齐。")


if __name__ == "__main__":
    main()
