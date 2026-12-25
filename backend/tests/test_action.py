"""7.2/7.3 单元测试：动作特征提取 + 分类器架构 + 未训练时拒绝输出。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402
import torch  # noqa: E402

from app.services.action_classifier import (  # noqa: E402
    ACTION_CLASSES,
    GRUClassifier,
    TCNClassifier,
    action_classifier,
    build_model,
)
from app.services.action_features import (  # noqa: E402
    FEATURE_DIM,
    extract_frame_features,
    normalize_skeleton,
    person_angles,
    resample_sequence,
)

PASS = 0


def check(name, ok, info=""):
    global PASS
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" | {info}" if info else ""))
    if not ok:
        raise SystemExit(f"测试失败于: {name}")
    PASS += 1


def kp_by_idx(points: dict, w=20, h=40):
    kp = [[0.0, 0.0, 0.9] for _ in range(17)]
    for i, (x, y) in points.items():
        kp[i] = [float(x), float(y), 0.9]
    return kp


def main():
    print("=== 归一化与角度 ===")
    kp = kp_by_idx({0: (110, 50), 5: (100, 100), 6: (120, 100), 11: (100, 200), 12: (120, 200)})
    mask = [1] * 17
    norm = normalize_skeleton(kp, mask)
    check("髋中点为原点(5/6 肩中→y=-1.0)", abs(norm[5][1] + 1.0) < 1e-3 and abs(norm[5][0] + 0.1) < 1e-3, str(norm[5]))
    check("鼻尖归一化(0,-1.5)", abs(norm[0][0]) < 1e-3 and abs(norm[0][1] + 1.5) < 1e-3, str(norm[0]))
    kp2 = kp_by_idx({0: (220, 100), 5: (200, 200), 6: (240, 200), 11: (200, 400), 12: (240, 400)})
    norm2 = normalize_skeleton(kp2, mask)
    check("尺度/平移不变性", abs(norm2[0][1] - norm[0][1]) < 1e-3 and abs(norm2[5][1] - norm[5][1]) < 1e-3)

    kp_e = kp_by_idx({5: (0, 0), 7: (0, 10), 9: (10, 10), 11: (0, 20), 12: (0, 20), 13: (0, 30), 15: (0, 40)})
    ang = person_angles(kp_e, mask)
    check("肘角 90°", abs(ang[0] - 90.0) < 0.01, str(ang))
    check("腿伸直膝角 180°", abs(ang[2] - 180.0) < 0.01, str(ang))

    print("=== 单帧特征 ===")
    kp_cg = kp_by_idx({5: (100, 100), 6: (120, 100), 7: (90, 150), 9: (100, 200), 11: (100, 200), 12: (120, 200)})
    kp_el = kp_by_idx({5: (300, 100), 6: (320, 100), 11: (300, 200), 12: (320, 200)})
    f = extract_frame_features(kp_cg, mask, kp_el, mask)
    check("特征维度=83", len(f) == FEATURE_DIM, f"dim={len(f)}")
    check("特征有限且非空", all(np.isfinite(f)) and any(v != 0 for v in f))
    f_missing = extract_frame_features(kp_by_idx({}), [0] * 17, kp_by_idx({}), [0] * 17)
    check("全缺失→全0特征", all(v == 0 for v in f_missing))

    print("=== 时间重采样（兼容不同FPS/丢帧） ===")
    times = [0.0, 0.1, 0.5, 0.9, 1.0]
    feats = [[t * 10.0] + [0.0] * (FEATURE_DIM - 1) for t in times]
    seq = resample_sequence(times, feats, 0.0, 1.0, 11)
    check("重采样输出形状 [11, D]", seq.shape == (11, FEATURE_DIM))
    check("线性插值正确(中点≈5.0)", abs(seq[5][0] - 5.0) < 0.6, f"{seq[5][0]:.2f}")
    check("首尾保持", abs(seq[0][0] - 0.0) < 1e-6 and abs(seq[-1][0] - 10.0) < 1e-6)
    seq15 = resample_sequence([i / 15.0 for i in range(15)], [[i] + [0.0] * (FEATURE_DIM - 1) for i in range(15)], 0.0, 14 / 15.0, 10)
    check("15fps 输入重采样为10帧", seq15.shape == (10, FEATURE_DIM))

    print("=== 分类器架构（仅前向形状，不代表已训练） ===")
    x = torch.randn(2, 30, FEATURE_DIM)
    for arch, cls in (("gru", GRUClassifier), ("tcn", TCNClassifier)):
        m = build_model(arch, FEATURE_DIM, len(ACTION_CLASSES))
        out = m(x)
        check(f"{arch} 输出形状 [2, {len(ACTION_CLASSES)}]", out.shape == (2, len(ACTION_CLASSES)) and isinstance(m, cls))

    print("=== 未训练时不得输出动作结果 ===")
    check("无真实模型时 is_available=False", action_classifier.is_available is False)
    try:
        action_classifier.predict(np.zeros((30, FEATURE_DIM), dtype=np.float32))
        check("未训练 predict 必须报错", False)
    except RuntimeError as exc:
        check("未训练 predict 报错 MODEL_NOT_TRAINED", "MODEL_NOT_TRAINED" in str(exc))

    print("=== 训练分组划分防泄漏 ===")
    from train_action import grouped_split

    groups = np.array([f"g{i % 10}" for i in range(60)], dtype=object)
    tr, va, te, counts = grouped_split(groups, seed=42)
    gtr, gva, gte = set(groups[tr]), set(groups[va]), set(groups[te])
    check("train/val/test 分组互不重叠", gtr.isdisjoint(gva) and gtr.isdisjoint(gte) and gva.isdisjoint(gte),
          f"counts={counts}")
    check("分组划分覆盖全部组", len(gtr | gva | gte) == 10)

    print(f"\n全部通过：{PASS} 项断言")


if __name__ == "__main__":
    main()
