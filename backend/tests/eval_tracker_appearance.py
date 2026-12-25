"""跟踪外观特征匹配对比评估：ByteTrack（IoU+运动） vs BoT-SORT+外观（IoU+HSV 直方图+运动）。

同一视频、同一批检测结果、同一帧数下比较轨迹稳定性（真实检测）。
用法（backend 目录）：../.venv/Scripts/python.exe tests/eval_tracker_appearance.py
"""
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models import VideoSource  # noqa: E402
from app.services.detector import person_detector  # noqa: E402
from app.services.tracker import PersonTracker  # noqa: E402
from app.services.video_source import FileVideoSource  # noqa: E402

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


def summarize(id_frames):
    lengths = [len(v) for v in id_frames.values()]
    if not lengths:
        return {"distinct_tracks": 0, "assignments": 0, "avg_len": 0, "max_len": 0, "short_tracks_le2": 0}
    long_tracks = sum(1 for l in lengths if l >= 10)
    return {
        "distinct_tracks": len(id_frames),
        "assignments": sum(lengths),
        "avg_len": round(sum(lengths) / len(lengths), 1),
        "max_len": max(lengths),
        "short_tracks_le2": sum(1 for l in lengths if l <= 2),
        "long_tracks_ge10": long_tracks,
    }


def run_one(frames, dets, tracker_type: str):
    settings.tracker_type = tracker_type
    tr = PersonTracker(frame_rate=30)
    id_frames = defaultdict(list)
    for f, r in zip(frames, dets):
        tracked = tr.update(r, f.frame_index, f.timestamp, f.image)
        for t in tracked:
            if t.track_id is not None:
                id_frames[t.track_id].append(f.frame_index)
    return summarize(id_frames), id_frames


def main():
    person_detector.ensure_loaded()
    s = SessionLocal()
    v7 = s.get(VideoSource, 7)
    v7_path = v7.path if v7 else None
    s.close()
    videos = [("sintel", Path(__file__).resolve().parents[2] / "storage" / "tmp" / "sintel.mp4")]
    if v7_path and Path(v7_path).exists():
        videos.append(("video7", Path(v7_path)))

    orig = settings.tracker_type
    try:
        for name, path in videos:
            frames = read_frames(path, N)
            n = len(frames)
            dets = [person_detector.detect(f.image) for f in frames]
            print(f"\n=== {name} | 前 {n} 帧 | 输入检测框数 {sum(r.person_count for r in dets)} ===")
            res_bt, _ = run_one(frames, dets, "bytetrack")
            res_bs, _ = run_one(frames, dets, "botsort")
            print(f"  ByteTrack(IoU+运动)    : {res_bt}")
            print(f"  BoT-SORT(IoU+外观+运动): {res_bs}")
            if res_bt["distinct_tracks"] and res_bs["distinct_tracks"]:
                print(f"  轨迹数变化: {res_bt['distinct_tracks']} → {res_bs['distinct_tracks']} "
                      f"| 短轨迹(≤2帧): {res_bt['short_tracks_le2']} → {res_bs['short_tracks_le2']}")
    finally:
        settings.tracker_type = orig


if __name__ == "__main__":
    main()
