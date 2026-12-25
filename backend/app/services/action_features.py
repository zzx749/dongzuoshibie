"""护理动作特征提取（7.2）：由姿态关键点构建归一化、分辨率无关的特征序列。

- 归一化骨骼：以髋部中点为原点、躯干长度为尺度（不依赖绝对像素）
- 关节角度：肘角、膝角、躯干倾角
- 相对特征：护工手腕相对老人髋部位置、髋部中心距
- 时序：按时间戳均匀重采样（兼容 15/24/30fps、丢帧），供时序分类器使用
"""
import math

import numpy as np

# COCO-17 关键点索引
NOSE = 0
L_SHOULDER, R_SHOULDER = 5, 6
L_ELBOW, R_ELBOW = 7, 8
L_WRIST, R_WRIST = 9, 10
L_HIP, R_HIP = 11, 12
L_KNEE, R_KNEE = 13, 14
L_ANKLE, R_ANKLE = 15, 16

PERSON_DIM = 39  # 归一化 17×2 + 5 角度
REL_DIM = 5
FEATURE_DIM = PERSON_DIM * 2 + REL_DIM  # 83


def _ok(mask, idx) -> bool:
    return mask is None or (idx < len(mask) and bool(mask[idx]))


def _pt(kp, mask, idx):
    if kp is None or idx >= len(kp) or not _ok(mask, idx):
        return None
    return (float(kp[idx][0]), float(kp[idx][1]))


def _mid(a, b):
    if a is None or b is None:
        return None
    return ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)


def torso_scale(kp, mask) -> float:
    """躯干长度（肩中点到髋中点），用于相对特征归一化；缺失返回 0。"""
    ls, rs = _pt(kp, mask, L_SHOULDER), _pt(kp, mask, R_SHOULDER)
    lh, rh = _pt(kp, mask, L_HIP), _pt(kp, mask, R_HIP)
    sh, hip = _mid(ls, rs), _mid(lh, rh)
    if sh is None or hip is None:
        return 0.0
    return math.hypot(sh[0] - hip[0], sh[1] - hip[1])


def _angle(a, b, c) -> float:
    """在 b 点的夹角（度）；任一缺失或退化返回 0。"""
    if a is None or b is None or c is None:
        return 0.0
    v1 = (a[0] - b[0], a[1] - b[1])
    v2 = (c[0] - b[0], c[1] - b[1])
    n1 = math.hypot(*v1)
    n2 = math.hypot(*v2)
    if n1 < 1e-6 or n2 < 1e-6:
        return 0.0
    cos = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2)))
    return round(math.degrees(math.acos(cos)), 2)


def normalize_skeleton(kp, mask):
    """返回 17×2 归一化坐标（缺失点置 0）。原点=髋部中点，尺度=肩中点到髋中点距离。"""
    lh, rh = _pt(kp, mask, L_HIP), _pt(kp, mask, R_HIP)
    ls, rs = _pt(kp, mask, L_SHOULDER), _pt(kp, mask, R_SHOULDER)
    hip_mid = _mid(lh, rh)
    sh_mid = _mid(ls, rs)
    out = [[0.0, 0.0] for _ in range(17)]
    if hip_mid is None:
        return out
    if sh_mid is not None:
        scale = math.hypot(sh_mid[0] - hip_mid[0], sh_mid[1] - hip_mid[1])
    else:
        scale = 0.0
    if scale < 1e-6:
        # 退化：不得已用可见点包围盒对角
        xs = [kp[i][0] for i in range(len(kp)) if _ok(mask, i)]
        ys = [kp[i][1] for i in range(len(kp)) if _ok(mask, i)]
        scale = max(1.0, math.hypot(max(xs) - min(xs), max(ys) - min(ys))) if xs else 1.0
    for i in range(17):
        p = _pt(kp, mask, i)
        if p is not None:
            out[i] = [round((p[0] - hip_mid[0]) / scale, 4), round((p[1] - hip_mid[1]) / scale, 4)]
    return out


def person_angles(kp, mask):
    """[肘L, 肘R, 膝L, 膝R, 躯干倾角]"""
    ls, rs = _pt(kp, mask, L_SHOULDER), _pt(kp, mask, R_SHOULDER)
    le, re = _pt(kp, mask, L_ELBOW), _pt(kp, mask, R_ELBOW)
    lw, rw = _pt(kp, mask, L_WRIST), _pt(kp, mask, R_WRIST)
    lh, rh = _pt(kp, mask, L_HIP), _pt(kp, mask, R_HIP)
    lk, rk = _pt(kp, mask, L_KNEE), _pt(kp, mask, R_KNEE)
    la, ra = _pt(kp, mask, L_ANKLE), _pt(kp, mask, R_ANKLE)
    elbow_l = _angle(ls, le, lw)
    elbow_r = _angle(rs, re, rw)
    knee_l = _angle(lh, lk, la)
    knee_r = _angle(rh, rk, ra)
    tilt = 0.0
    sh_mid, hip_mid = _mid(ls, rs), _mid(lh, rh)
    if sh_mid is not None and hip_mid is not None:
        dx = sh_mid[0] - hip_mid[0]
        dy = sh_mid[1] - hip_mid[1]
        if abs(dx) > 1e-6 or abs(dy) > 1e-6:
            tilt = round(math.degrees(math.atan2(abs(dx), abs(dy))), 2)
    return [elbow_l, elbow_r, knee_l, knee_r, tilt]


def person_features(kp, mask):
    flat = []
    for x, y in normalize_skeleton(kp, mask):
        flat.extend([x, y])
    flat.extend(person_angles(kp, mask))
    return flat  # 34 + 5 = 39


def extract_frame_features(cg_kp, cg_mask, el_kp, el_mask):
    """单帧双人特征：护工 39 + 老人 39 + 相对 5 = 83 维。

    相对特征按两人平均躯干长度归一（无量纲），与像素/米等坐标单位无关。
    """
    f = person_features(cg_kp, cg_mask) + person_features(el_kp, el_mask)
    scales = [s for s in (torso_scale(cg_kp, cg_mask), torso_scale(el_kp, el_mask)) if s > 1e-6]
    scale = (sum(scales) / len(scales)) if scales else 1.0
    rel = [0.0, 0.0, 0.0, 0.0, 0.0]
    el_hip = _mid(_pt(el_kp, el_mask, L_HIP), _pt(el_kp, el_mask, R_HIP))
    cg_hl = _mid(_pt(cg_kp, cg_mask, L_HIP), _pt(cg_kp, cg_mask, R_HIP))
    cg_lw = _pt(cg_kp, cg_mask, L_WRIST)
    cg_rw = _pt(cg_kp, cg_mask, R_WRIST)
    if el_hip is not None:
        if cg_lw is not None:
            rel[0] = (cg_lw[0] - el_hip[0]) / scale
            rel[1] = (cg_lw[1] - el_hip[1]) / scale
        if cg_rw is not None:
            rel[2] = (cg_rw[0] - el_hip[0]) / scale
            rel[3] = (cg_rw[1] - el_hip[1]) / scale
        if cg_hl is not None:
            rel[4] = math.hypot(cg_hl[0] - el_hip[0], cg_hl[1] - el_hip[1]) / scale
    return [round(float(v), 4) for v in (f + rel)]


def resample_sequence(times, feats, t_start: float, t_end: float, n_frames: int) -> np.ndarray:
    """按时间戳把特征序列线性插值重采样为固定 n_frames（兼容不同 FPS / 丢帧）。"""
    if len(times) == 0 or t_end <= t_start:
        return np.zeros((n_frames, FEATURE_DIM), dtype=np.float32)
    times_arr = np.asarray(times, dtype=np.float64)
    feats_arr = np.asarray(feats, dtype=np.float32)
    order = np.argsort(times_arr)
    times_arr, feats_arr = times_arr[order], feats_arr[order]
    targets = np.linspace(t_start, t_end, n_frames)
    out = np.zeros((n_frames, feats_arr.shape[1]), dtype=np.float32)
    for i, t in enumerate(targets):
        if t <= times_arr[0]:
            out[i] = feats_arr[0]
        elif t >= times_arr[-1]:
            out[i] = feats_arr[-1]
        else:
            j = int(np.searchsorted(times_arr, t) - 1)
            j = max(0, min(j, len(times_arr) - 2))
            t0, t1 = times_arr[j], times_arr[j + 1]
            alpha = 0.0 if t1 <= t0 else (t - t0) / (t1 - t0)
            out[i] = feats_arr[j] * (1 - alpha) + feats_arr[j + 1] * alpha
    return out
