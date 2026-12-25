"""第七阶段 7.1 姿态提取单元测试（裁剪/映射/匹配/边界）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.pose_extractor import _iou_xyxy, build_crop  # noqa: E402
from app.services.video_source import FileVideoSource  # noqa: E402

PASS = 0


def check(name, ok, info=""):
    global PASS
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" | {info}" if info else ""))
    if not ok:
        raise SystemExit(f"测试失败于: {name}")
    PASS += 1


def read_frame(video_path, idx):
    src = FileVideoSource(video_path)
    src.open()
    try:
        while True:
            f = src.read()
            if f is None or f.frame_index == idx:
                return f
    finally:
        src.close()


def main():
    print("=== 裁剪与几何 ===")
    c = build_crop((100, 100, 200, 300), 640, 480, 0.25, 32)
    check("正常裁剪+扩展", c == (75, 50, 225, 350), str(c))
    c2 = build_crop((0, 0, 100, 100), 640, 480, 0.25, 32)
    check("越界裁剪clamp到画面", c2 == (0, 0, 125, 125), str(c2))
    check("过小框拒绝", build_crop((10, 10, 25, 25), 640, 480, 0.25, 32) is None)
    check("非法框(面积0)拒绝", build_crop((10, 10, 10, 50), 640, 480, 0.25, 32) is None)
    check("IoU 相同=1", abs(_iou_xyxy([10, 10, 50, 50], [10, 10, 50, 50]) - 1.0) < 1e-9)
    check("IoU 不重叠=0", _iou_xyxy([0, 0, 10, 10], [20, 20, 30, 30]) == 0.0)

    print("=== 真实帧姿态提取（sintel 帧41，track3/track11） ===")
    video = Path(__file__).resolve().parents[2] / "storage" / "tmp" / "sintel.mp4"
    frame = read_frame(str(video), 41)
    from app.services.pose_extractor import pose_extractor

    bbox_cg = (453, 346, 515, 421)
    r_cg = pose_extractor.extract_for_bbox(frame.image, bbox_cg)
    check("护工框姿态提取成功", r_cg.quality_status in ("observed", "low_confidence") and r_cg.keypoints is not None,
          f"{r_cg.quality_status}/{r_cg.reason}")
    check("关键点数17×3结构", len(r_cg.keypoints) == 17 and len(r_cg.keypoints[0]) == 3)
    check("valid_mask长度17", len(r_cg.valid_mask) == 17)
    check("坐标映射回原图范围",
          all(0 <= p[0] <= frame.width and 0 <= p[1] <= frame.height for p in r_cg.keypoints),
          f"max x={max(p[0] for p in r_cg.keypoints):.0f} max y={max(p[1] for p in r_cg.keypoints):.0f}")

    bbox_el = (645, 355, 668, 416)
    r_el = pose_extractor.extract_for_bbox(frame.image, bbox_el)
    check("老人框姿态提取成功", r_el.quality_status in ("observed", "low_confidence") and r_el.keypoints is not None,
          f"{r_el.quality_status}/{r_el.reason}")

    # 匹配正确性：返回的人员框应与输入 bbox 高重叠
    if r_cg.bbox:
        check("姿态框与指定bbox匹配(IoU>=阈值)", _iou_xyxy(r_cg.bbox, bbox_cg) >= 0.25,
              f"iou={_iou_xyxy(r_cg.bbox, bbox_cg):.2f}")
    else:
        check("姿态框与指定bbox匹配(IoU>=阈值)", False, "bbox None")

    # 空区域（无人）→ 不产生虚假关键点
    r_empty = pose_extractor.extract_for_bbox(frame.image, (5, 5, 60, 90))
    check("无人区域不产生虚假姿态", r_empty.quality_status in ("missing", "low_quality") and r_empty.keypoints is None,
          f"{r_empty.quality_status}/{r_empty.reason}")

    print("=== 姿态候选匹配（IoU + 中心距离 + 歧义拒绝） ===")
    from app.services.pose_extractor import select_pose_candidate

    target = (0, 0, 200, 100)
    idx, reason = select_pose_candidate(target, [[0, 0, 200, 100]], 0.25, 0.5, 0.15)
    check("单一良好候选被选中", idx == 0 and reason is None)
    idx, reason = select_pose_candidate([], [], 0.25, 0.5, 0.15)
    check("无姿态框→NO_POSE_DETECTED", idx is None and reason == "NO_POSE_DETECTED")
    idx, reason = select_pose_candidate(target, [[150, 0, 350, 100]], 0.25, 0.5, 0.15)
    check("IoU不足→MATCH_FAILED", idx is None and reason == "MATCH_FAILED")
    idx, reason = select_pose_candidate(target, [[101, 0, 301, 100]], 0.25, 0.5, 0.15)
    check("中心偏离过大→CENTER_MISMATCH", idx is None and reason == "CENTER_MISMATCH", str(reason))
    idx, reason = select_pose_candidate(target, [[0, 0, 200, 100], [10, 0, 210, 100]], 0.25, 0.5, 0.15)
    check("两候选IoU接近→AMBIGUOUS_MATCH", idx is None and reason == "AMBIGUOUS_MATCH", str(reason))
    idx, reason = select_pose_candidate(target, [[0, 0, 200, 100], [150, 0, 350, 100]], 0.25, 0.5, 0.15)
    check("最优明显领先时选最优", idx == 0 and reason is None)

    print(f"\n全部通过：{PASS} 项断言")


if __name__ == "__main__":
    main()
