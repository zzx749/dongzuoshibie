"""护理动作数据集构建：manifest（标注片段）→ clips.npz（X/y/groups）。

用法（backend 目录）：
  ../.venv/Scripts/python.exe build_action_dataset.py --manifest ../storage/action_dataset/manifest.json
标注片段需来自已绑定且身份一致的任务，且片段内护工/老人姿态均有效。无有效片段时不生成数据（不伪造）。
"""
import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models import FrameQuality, PoseFrame  # noqa: E402
from app.services.action_classifier import ACTION_CLASSES  # noqa: E402
from app.services.action_features import extract_frame_features, resample_sequence  # noqa: E402


def build_clip(db, task_id: int, start_frame: int, end_frame: int):
    poses = (
        db.query(PoseFrame)
        .filter(
            PoseFrame.task_id == task_id,
            PoseFrame.frame_index >= start_frame,
            PoseFrame.frame_index <= end_frame,
        )
        .order_by(PoseFrame.frame_index)
        .all()
    )
    cg = {p.frame_index: p for p in poses if p.role == "CAREGIVER"}
    el = {p.frame_index: p for p in poses if p.role == "ELDER"}
    # 低质帧过滤：不可信帧不参与特征
    untrusted = {
        fi for (fi,) in db.query(FrameQuality.frame_index)
        .filter(
            FrameQuality.task_id == task_id,
            FrameQuality.is_trusted.is_(False),
        )
        .all()
    }
    times, feats = [], []
    for fi in sorted(set(cg) & set(el)):
        if fi in untrusted:
            continue
        cp, ep = cg[fi], el[fi]
        if not cp.keypoints or not ep.keypoints:
            continue
        if cp.quality_status not in ("observed", "low_confidence") or ep.quality_status not in ("observed", "low_confidence"):
            continue
        times.append(cp.timestamp)
        feats.append(extract_frame_features(cp.keypoints, cp.keypoint_valid_mask, ep.keypoints, ep.keypoint_valid_mask))
    if len(times) < 3:
        return None
    return resample_sequence(times, feats, times[0], times[-1], settings.action_frames)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=str(Path(__file__).resolve().parents[1] / "storage" / "action_dataset" / "manifest.json"))
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "storage" / "action_dataset" / "clips.npz"))
    args = ap.parse_args()

    manifest_path = Path(args.manifest)
    if not manifest_path.exists():
        raise SystemExit(
            f"未找到标注清单: {manifest_path}\n"
            "请先按 docs/action_dataset_spec.md 完成真实标注并导出 manifest.json；没有真实标注数据不能构建数据集。"
        )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    clips = manifest.get("clips", [])
    if not clips:
        raise SystemExit("manifest.clips 为空，无法构建数据集")

    db = SessionLocal()
    X, y, groups = [], [], []
    skipped = 0
    for i, clip in enumerate(clips):
        label = clip.get("label")
        if label not in ACTION_CLASSES:
            print(f"跳过 clip#{i}: 未知标签 {label}")
            skipped += 1
            continue
        seq = build_clip(db, int(clip["task_id"]), int(clip["start_frame"]), int(clip["end_frame"]))
        if seq is None:
            print(f"跳过 clip#{i}: 姿态有效帧不足（需要护工+老人同时有效的 ≥3 帧）")
            skipped += 1
            continue
        X.append(seq)
        y.append(ACTION_CLASSES.index(label))
        groups.append(str(clip.get("group", f"task{clip['task_id']}")))
    db.close()

    if not X:
        raise SystemExit("没有有效片段（姿态数据不足或标签无效），未生成数据集。")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    X_arr = np.stack(X).astype(np.float32)
    y_arr = np.array(y, dtype=np.int64)
    g_arr = np.array(groups, dtype=object)
    np.savez(out, X=X_arr, y=y_arr, groups=g_arr)
    meta = {
        "dataset_version": manifest.get("dataset_version", "unknown"),
        "classes": ACTION_CLASSES,
        "num_clips": int(len(X)),
        "skipped": skipped,
        "label_counts": dict(Counter(ACTION_CLASSES[int(v)] for v in y_arr)),
        "group_count": int(len(set(groups))),
        "frames": settings.action_frames,
        "feature_dim": int(X_arr.shape[-1]),
        "created_at": datetime.now().isoformat(),
    }
    (out.parent / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"数据集已生成: {out}")
    print(json.dumps(meta, ensure_ascii=False))


if __name__ == "__main__":
    main()
