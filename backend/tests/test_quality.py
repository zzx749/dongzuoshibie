"""低质帧处理单元测试：遮挡/模糊/过曝判定、质量分值、相邻帧插值。"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.db.base import Base  # noqa: E402
from app.models import AnalysisTask, FrameQuality, PoseFrame, VideoSource  # noqa: E402
from app.services.frame_quality import assess_frame, interpolate_untrusted, occlusion_ratio  # noqa: E402

PASS = 0


def check(name, ok, info=""):
    global PASS
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" | {info}" if info else ""))
    if not ok:
        raise SystemExit(f"测试失败于: {name}")
    PASS += 1


def main():
    print("=== 遮挡占比 ===")
    check("完全覆盖=1.0", abs(occlusion_ratio([0, 0, 100, 100], [[0, 0, 100, 100]]) - 1.0) < 1e-6)
    check("覆盖一半=0.5", abs(occlusion_ratio([0, 0, 100, 100], [[0, 0, 100, 50]]) - 0.5) < 0.02)
    check("无重叠=0", occlusion_ratio([0, 0, 100, 100], [[200, 200, 300, 300]]) == 0.0)
    check("两框并集覆盖一半≈0.5", abs(occlusion_ratio([0, 0, 100, 100], [[0, 0, 100, 25], [0, 25, 100, 50]]) - 0.5) < 0.03)
    check("零面积目标=0", occlusion_ratio([10, 10, 10, 50], [[0, 0, 100, 100]]) == 0.0)

    print("=== 模糊 / 过曝 / 正常 ===")
    sharp = np.random.randint(0, 255, (120, 120, 3), dtype=np.uint8)
    r_sharp = assess_frame(sharp, [])
    check("清晰帧不判模糊", "BLUR" not in r_sharp.reasons and r_sharp.is_trusted, f"blur={r_sharp.blur_score}")
    solid = np.full((120, 120, 3), 128, dtype=np.uint8)
    r_blur = assess_frame(solid, [])
    check("模糊帧→BLUR且不可信", "BLUR" in r_blur.reasons and not r_blur.is_trusted and r_blur.quality_score < 100)
    white = np.full((120, 120, 3), 255, dtype=np.uint8)
    r_over = assess_frame(white, [])
    check("过曝帧→OVEREXPOSED且不可信", "OVEREXPOSED" in r_over.reasons and not r_over.is_trusted, str(r_over.reasons))

    print("=== 遮挡判定 ===")
    target = [0, 0, 100, 100]
    other = [0, 0, 100, 60]  # 覆盖 60% > 50%
    r_occ = assess_frame(sharp, [target, other], [target])
    check("目标被遮挡60%→OCCLUDED且不可信", "OCCLUDED" in r_occ.reasons and not r_occ.is_trusted, f"occ={r_occ.occlusion_ratio}")
    r_ok = assess_frame(sharp, [target, [0, 0, 100, 30]], [target])  # 30% 不超阈值
    check("遮挡30%未超阈值→可信", r_ok.is_trusted and r_ok.quality_score == 100.0, f"occ={r_ok.occlusion_ratio}")

    print("=== 相邻帧插值补全（临时库） ===")
    tmp = Path(tempfile.mkdtemp(prefix="dzx_q_")) / "q.db"
    eng = create_engine(f"sqlite:///{tmp.as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng)
    db = S()
    db.add(VideoSource(id=1, name="v", source_type="file", path="x.mp4"))
    db.add(AnalysisTask(id=1, video_source_id=1, status="success"))
    db.add(FrameQuality(task_id=1, frame_index=0, timestamp=0.0, quality_score=100, is_trusted=True, reasons=[]))
    db.add(FrameQuality(task_id=1, frame_index=1, timestamp=0.04, quality_score=40, is_trusted=False, reasons=["BLUR"], interpolated=False))
    db.add(FrameQuality(task_id=1, frame_index=2, timestamp=0.08, quality_score=40, is_trusted=False, reasons=["BLUR"], interpolated=False))
    db.add(FrameQuality(task_id=1, frame_index=3, timestamp=0.12, quality_score=100, is_trusted=True, reasons=[]))
    db.add(PoseFrame(task_id=1, track_id=1, person_id=1, role="CAREGIVER", frame_index=0, timestamp=0.0, bbox=[0, 0, 10, 10], keypoints=[[0.0, 0.0, 0.9]] * 17, keypoint_valid_mask=[1] * 17, quality_status="observed"))
    db.add(PoseFrame(task_id=1, track_id=2, person_id=2, role="ELDER", frame_index=0, timestamp=0.0, bbox=[0, 0, 10, 10], keypoints=[[10.0, 10.0, 0.9]] * 17, keypoint_valid_mask=[1] * 17, quality_status="observed"))
    db.add(PoseFrame(task_id=1, track_id=1, person_id=1, role="CAREGIVER", frame_index=3, timestamp=0.12, bbox=[0, 0, 10, 10], keypoints=[[3.0, 3.0, 0.9]] * 17, keypoint_valid_mask=[1] * 17, quality_status="observed"))
    db.add(PoseFrame(task_id=1, track_id=2, person_id=2, role="ELDER", frame_index=3, timestamp=0.12, bbox=[0, 0, 10, 10], keypoints=[[13.0, 13.0, 0.9]] * 17, keypoint_valid_mask=[1] * 17, quality_status="observed"))
    db.commit()
    n = interpolate_untrusted(db, 1)
    db.commit()
    check("插值补全不可信帧数=2", n == 2)
    fq1 = db.query(FrameQuality).filter(FrameQuality.task_id == 1, FrameQuality.frame_index == 1).first()
    cg1 = fq1.interpolated_keypoints["CAREGIVER"][0]
    check("插值坐标线性正确(frame1→x=1.0)", fq1.interpolated and abs(cg1[0] - 1.0) < 1e-6, f"cg={cg1}")
    fq2 = db.query(FrameQuality).filter(FrameQuality.task_id == 1, FrameQuality.frame_index == 2).first()
    cg2 = fq2.interpolated_keypoints["CAREGIVER"][0]
    check("插值坐标线性正确(frame2→x=2.0)", fq2.interpolated and abs(cg2[0] - 2.0) < 1e-6, f"cg={cg2}")
    fq0 = db.query(FrameQuality).filter(FrameQuality.task_id == 1, FrameQuality.frame_index == 0).first()
    check("可信帧不插值", fq0.interpolated is False)
    db.close()
    eng.dispose()
    import shutil
    shutil.rmtree(tmp.parent, ignore_errors=True)

    print(f"\n全部通过：{PASS} 项断言")


if __name__ == "__main__":
    main()
