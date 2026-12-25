"""跟踪外观特征匹配（BoT-SORT）单元测试。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.services.detector import person_detector  # noqa: E402
from app.services.tracker import PersonTracker, appearance_embedding  # noqa: E402
from app.services.video_source import FileVideoSource  # noqa: E402

PASS = 0


def check(name, ok, info=""):
    global PASS
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" | {info}" if info else ""))
    if not ok:
        raise SystemExit(f"测试失败于: {name}")
    PASS += 1


def main():
    print("=== 外观特征（HSV 颜色直方图） ===")
    blue = np.zeros((100, 100, 3), np.uint8)
    blue[:] = (255, 0, 0)
    red = np.zeros((100, 100, 3), np.uint8)
    red[:] = (0, 0, 255)
    green = np.zeros((100, 100, 3), np.uint8)
    green[:] = (0, 255, 0)
    eb = appearance_embedding(blue, (10, 10, 90, 90))
    er = appearance_embedding(red, (10, 10, 90, 90))
    eg = appearance_embedding(green, (10, 10, 90, 90))
    check("特征维度 128 且 L2 归一化", eb.shape == (128,) and abs(float(np.linalg.norm(eb)) - 1.0) < 1e-5, str(eb.shape))
    check("同色相似度高", float(np.dot(eb, eb)) > 0.999)
    check("异色相似度低(蓝vs红)", float(np.dot(eb, er)) < 0.3, f"{float(np.dot(eb, er)):.3f}")
    check("异色相似度低(蓝vs绿)", float(np.dot(eb, eg)) < 0.3, f"{float(np.dot(eb, eg)):.3f}")

    print("=== BoT-SORT + 外观 跟踪（真实 sintel 前 60 帧） ===")
    check("默认配置: botsort + 外观开启", settings.tracker_type == "botsort" and settings.tracker_appearance is True)
    person_detector.ensure_loaded()
    video = Path(__file__).resolve().parents[2] / "storage" / "tmp" / "sintel.mp4"
    tracker = PersonTracker(frame_rate=24)
    check("实例为 BOTSORT 且启用外观", tracker._tracker.__class__.__name__ == "BOTSORT" and tracker._appearance is True)
    src = FileVideoSource(str(video))
    src.open()
    ids = set()
    frames = 0
    while frames < 60:
        f = src.read()
        if f is None:
            break
        r = person_detector.detect(f.image)
        tracked = tracker.update(r, f.frame_index, f.timestamp, f.image)  # 传图像 → 外观特征
        for t in tracked:
            if t.track_id is not None:
                ids.add(t.track_id)
        frames += 1
    src.close()
    check("外观跟踪正常运行并分配 track_id", len(ids) >= 1, f"ids={sorted(ids)}")

    # 不传图像也能安全运行（回退 IoU/运动）
    t2 = PersonTracker(frame_rate=24)
    r = person_detector.detect(f.image)
    out = t2.update(r, 0, 0.0)
    check("不传图像时安全运行(回退IoU/运动)", isinstance(out, list))

    print("=== ByteTrack 回退配置 ===")
    orig = settings.tracker_type
    try:
        settings.tracker_type = "bytetrack"
        t3 = PersonTracker(frame_rate=24)
        check("TRACKER_TYPE=bytetrack → BYTETracker 且不走外观",
              t3._tracker.__class__.__name__ == "BYTETracker" and t3._appearance is False)
    finally:
        settings.tracker_type = orig

    print(f"\n全部通过：{PASS} 项断言")


if __name__ == "__main__":
    main()
