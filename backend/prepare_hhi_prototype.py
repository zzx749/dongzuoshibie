"""HHI-Assist 公开骨架数据 → 本项目 83 维特征集的「起身协助扶助方式」原型数据集。

数据来源：HHI-Assist（EPFL，IEEE RA-L 2025；HuggingFace `jose-barreiros-tri/hhi-assist`，CC BY-NC-SA 4.0）。
仅作研究原型；被照护者为真实人（非假人），但为 mocap(BVH) 骨架、非本系统 YOLO-Pose 视频数据。

任务映射（公开数据仅有「起身协助」类，按扶助方式分 4 类）：
  0 ASSIST_STAND_FULL  FullAssist（全身辅助）
  1 ASSIST_STAND_HUG   Hug（前扶/环抱）
  2 ASSIST_STAND_SIDE  SideAssist（侧扶）
  3 ASSIST_STAND_LEVER Lever（杠杆扶助）

用法（backend 目录）：
  ../.venv/Scripts/python.exe prepare_hhi_prototype.py --download-only   # 并行下载选定子集
  ../.venv/Scripts/python.exe prepare_hhi_prototype.py --build           # 解析 BVH → 特征 → npz
"""
import argparse
import concurrent.futures
import json
import math
import re
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.services.action_features import extract_frame_features, resample_sequence  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "storage" / "hhi_assist"
OUT_DIR = ROOT / "storage" / "action_dataset_prototype"
PAIRS = ["BC-HKG", "ED-MT", "KT-MA", "OP-MF", "BC-LPR"]
VARIANT_LABELS = {"FullAssist": "ASSIST_STAND_FULL", "Hug": "ASSIST_STAND_HUG", "SideAssist": "ASSIST_STAND_SIDE", "Lever": "ASSIST_STAND_LEVER"}
CLASSES = list(VARIANT_LABELS.values())
HF_API = "https://huggingface.co/api/datasets/jose-barreiros-tri/hhi-assist?blobs=true"
HF_RESOLVE = "https://huggingface.co/datasets/jose-barreiros-tri/hhi-assist/resolve/main/"
WIN_SEC = 2.0
STEP_SEC = 1.0

# COCO-17 索引 ← HHI-Assist 关节名（13 个有效点；眼/耳 1-4 无效）
COCO_FROM_JOINT = {
    0: "Head", 5: "LeftArm", 6: "RightArm", 7: "LeftForeArm", 8: "RightForeArm",
    9: "LeftHand", 10: "RightHand", 11: "LeftUpLeg", 12: "RightUpLeg",
    13: "LeftLeg", 14: "RightLeg", 15: "LeftFoot", 16: "RightFoot",
}
COCO_MASK = [1 if i in COCO_FROM_JOINT else 0 for i in range(17)]


# ----------------------------- 文件选择 / 下载 -----------------------------
def list_selected():
    req = urllib.request.Request(HF_API, headers={"User-Agent": "Mozilla/5.0"})
    d = json.loads(urllib.request.urlopen(req, timeout=60).read().decode())
    files = [s["rfilename"] for s in d["siblings"] if s["rfilename"].endswith(".bvh")]
    takes = defaultdict(list)
    for p in files:
        pair = p.split("/")[0]
        if pair not in PAIRS:
            continue
        base = p.split("/")[-1]
        key = re.sub(r"_[A-Za-z]+_50\.bvh$", "", base)
        takes[(pair, key)].append(p)
    selected = []
    for (pair, key), ps in takes.items():
        if len(ps) != 2:
            continue
        if not re.search(r"\)_(FullAssist|Hug|SideAssist|Lever)", key):
            continue
        selected.extend(ps)
    return selected


def download(files):
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    def dl(rel):
        dst = RAW_DIR / rel
        if dst.exists() and dst.stat().st_size > 1024:
            return rel, True, 0
        dst.parent.mkdir(parents=True, exist_ok=True)
        url = HF_RESOLVE + urllib.parse.quote(rel)
        for attempt in range(3):
            try:
                data = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=120).read()
                dst.write_bytes(data)
                return rel, True, len(data)
            except Exception:  # noqa: BLE001
                time.sleep(1.5 * (attempt + 1))
        return rel, False, 0

    ok = 0
    total = 0
    t0 = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        for i, (rel, success, size) in enumerate(ex.map(dl, files), 1):
            if success:
                ok += 1
                total += size
            if i % 50 == 0 or i == len(files):
                print(f"downloaded {i}/{len(files)} ok={ok} MB={total/1024/1024:.0f} elapsed={time.time()-t0:.0f}s", flush=True)
    print(f"DONE ok={ok}/{len(files)} MB={total/1024/1024:.0f}")


# ----------------------------- BVH 解析 / FK -----------------------------
def parse_bvh(path: Path):
    text = path.read_text(encoding="utf-8", errors="ignore")
    hier, motion = text.split("MOTION", 1)
    toks = re.findall(r"ROOT|JOINT|OFFSET|CHANNELS|End|[{}]|[^\s{}]+", hier)
    joints: list[dict] = []
    pos = [1]  # skip HIERARCHY

    def read_joint(parent):
        name = toks[pos[0] + 1]
        pos[0] += 2
        assert toks[pos[0]] == "{"
        pos[0] += 1
        j = {"name": name.split(":")[-1], "parent": parent, "offset": [0.0, 0.0, 0.0], "channels": []}
        joints.append(j)
        idx = len(joints) - 1
        while pos[0] < len(toks):
            tk = toks[pos[0]]
            if tk == "}":
                pos[0] += 1
                break
            if tk == "OFFSET":
                j["offset"] = [float(toks[pos[0] + 1]), float(toks[pos[0] + 2]), float(toks[pos[0] + 3])]
                pos[0] += 4
            elif tk == "CHANNELS":
                n = int(toks[pos[0] + 1])
                j["channels"] = toks[pos[0] + 2:pos[0] + 2 + n]
                pos[0] += 2 + n
            elif tk == "JOINT":
                read_joint(idx)
            elif tk == "End":
                pos[0] += 1
                while toks[pos[0]] != "}":
                    pos[0] += 1
                pos[0] += 1
            else:
                pos[0] += 1
        return idx

    read_joint(None)
    mi = 0
    for j in joints:
        j["mi"] = mi
        mi += len(j["channels"])
    lines = [ln for ln in motion.strip().split("\n") if ln.strip()]
    nf = int(lines[0].split(":")[1])
    ft = float(lines[1].split(":")[1])
    data = np.array([[float(x) for x in ln.split()] for ln in lines[2:2 + nf]], dtype=np.float64)
    return joints, data, ft


def _euler_zyx(angles: np.ndarray) -> np.ndarray:
    """angles: (F,3) [Zrotation, Xrotation, Yrotation] 度 → (F,3,3)，R = Rz @ Rx @ Ry。"""
    rz, rx, ry = np.radians(angles[:, 0]), np.radians(angles[:, 1]), np.radians(angles[:, 2])
    cz, sz, cx, sx, cy, sy = np.cos(rz), np.sin(rz), np.cos(rx), np.sin(rx), np.cos(ry), np.sin(ry)
    F = angles.shape[0]
    Rz = np.zeros((F, 3, 3)); Rx = np.zeros((F, 3, 3)); Ry = np.zeros((F, 3, 3))
    Rz[:, 0, 0] = cz; Rz[:, 0, 1] = -sz; Rz[:, 1, 0] = sz; Rz[:, 1, 1] = cz; Rz[:, 2, 2] = 1
    Rx[:, 0, 0] = 1; Rx[:, 1, 1] = cx; Rx[:, 1, 2] = -sx; Rx[:, 2, 1] = sx; Rx[:, 2, 2] = cx
    Ry[:, 0, 0] = cy; Ry[:, 0, 2] = sy; Ry[:, 1, 1] = 1; Ry[:, 2, 0] = -sy; Ry[:, 2, 2] = cy
    return Rz @ Rx @ Ry


def fk_world(joints, data):
    """返回 {joint_name: (F,3) 世界坐标}。"""
    world_pos: dict[str, np.ndarray] = {}
    world_rot: dict[str, np.ndarray] = {}
    for j in joints:
        ch = j["channels"]
        if j["parent"] is None:
            pos = data[:, j["mi"]:j["mi"] + 3]
            rot = _euler_zyx(data[:, j["mi"] + 3:j["mi"] + 6])
            world_pos[j["name"]] = pos
            world_rot[j["name"]] = rot
        else:
            rot = _euler_zyx(data[:, j["mi"]:j["mi"] + 3])
            p = world_pos[joints[j["parent"]]["name"]]
            pr = world_rot[joints[j["parent"]]["name"]]
            o = np.asarray(j["offset"], dtype=np.float64)
            world_pos[j["name"]] = p + np.einsum("fij,j->fi", pr, o)
            world_rot[j["name"]] = pr @ rot
    return world_pos


def to_coco17(world):
    """(21 关节世界坐标) → COCO-17 关键点（投影 X,-Y；13 有效点）。(F,17,3)。"""
    F = next(iter(world.values())).shape[0]
    kp = np.zeros((F, 17, 3), dtype=np.float64)
    for idx, jname in COCO_FROM_JOINT.items():
        if jname not in world:
            continue
        w = world[jname]
        kp[:, idx, 0] = w[:, 0]      # X 前向
        kp[:, idx, 1] = -w[:, 1]     # -Y 向下（图像坐标系）
        kp[:, idx, 2] = 1.0
    return kp


# ----------------------------- 配对 / 构建 -----------------------------
def role_of_files(rel_paths):
    res = {}
    for p in rel_paths:
        base = p.split("/")[-1]
        m = re.search(r"_([A-Za-z]{1,3})_50\.bvh$", base)
        if not m:
            continue
        res[m.group(1).upper()] = p
    return res


def parse_roles(key):
    m_cg = re.search(r"([A-Za-z]{1,3})\s*\(CG\)", key)
    m_cr = re.search(r"([A-Za-z]{1,3})\s*\(CR\)", key)
    return (m_cg.group(1).upper() if m_cg else None, m_cr.group(1).upper() if m_cr else None)


def build():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    takes = defaultdict(list)
    for p in list_selected():
        pair = p.split("/")[0]
        base = p.split("/")[-1]
        key = re.sub(r"_[A-Za-z]+_50\.bvh$", "", base)
        takes[(pair, key)].append(p)

    X, y, groups = [], [], []
    skipped = 0
    processed = 0
    for (pair, key), rels in sorted(takes.items()):
        mv = re.search(r"\)_(FullAssist|Hug|SideAssist|Lever)", key)
        if not mv or len(rels) != 2:
            skipped += 1
            continue
        variant = mv.group(1)
        label = CLASSES.index(VARIANT_LABELS[variant])
        cg_init, cr_init = parse_roles(key)
        if not cg_init or not cr_init:
            skipped += 1
            continue
        paths = role_of_files(rels)
        if cg_init not in paths or cr_init not in paths:
            skipped += 1
            continue
        cg_path = RAW_DIR / paths[cg_init]
        cr_path = RAW_DIR / paths[cr_init]
        if not cg_path.exists() or not cr_path.exists():
            skipped += 1
            continue
        try:
            j_cg, d_cg, ft_cg = parse_bvh(cg_path)
            j_cr, d_cr, _ = parse_bvh(cr_path)
            n = min(len(d_cg), len(d_cr))
            if n < 30:
                skipped += 1
                continue
            cg_kp = to_coco17(fk_world(j_cg, d_cg[:n]))
            cr_kp = to_coco17(fk_world(j_cr, d_cr[:n]))
            feats = np.array(
                [extract_frame_features(cg_kp[i], COCO_MASK, cr_kp[i], COCO_MASK) for i in range(n)],
                dtype=np.float32,
            )
            fps = 1.0 / ft_cg
            t = np.arange(n) / fps
            t_end = t[-1]
            t0 = 0.0
            while t0 + WIN_SEC <= t_end + 1e-6:
                sel = np.where((t >= t0) & (t <= t0 + WIN_SEC))[0]
                if len(sel) >= 5:
                    seq = resample_sequence(t[sel], feats[sel], t0, t0 + WIN_SEC, settings.action_frames)
                    X.append(seq)
                    y.append(label)
                    groups.append(pair)
                t0 += STEP_SEC
            processed += 1
        except Exception as exc:  # noqa: BLE001
            print("skip", pair, key[:40], "err", str(exc)[:80])
            skipped += 1

    if not X:
        raise SystemExit("没有有效样本")
    X_arr = np.stack(X).astype(np.float32)
    y_arr = np.array(y, dtype=np.int64)
    g_arr = np.array(groups, dtype=object)
    out = OUT_DIR / "clips_hhi.npz"
    np.savez(out, X=X_arr, y=y_arr, groups=g_arr)
    meta = {
        "dataset_version": "hhi-assist-proto-v1",
        "source": "HHI-Assist (HuggingFace jose-barreiros-tri/hhi-assist)",
        "license": "CC BY-NC-SA 4.0 (non-commercial)",
        "note": "公开 mocap 骨架代理数据，非本系统 YOLO-Pose 视频数据；仅覆盖起身协助扶助方式",
        "classes": CLASSES,
        "takes_processed": processed,
        "takes_skipped": skipped,
        "num_windows": int(len(X)),
        "label_counts": {CLASSES[i]: int(v) for i, v in Counter(y_arr.tolist()).items()},
        "group_counts": {g: int(v) for g, v in Counter(groups).items()},
        "frames": settings.action_frames,
        "feature_dim": int(X_arr.shape[-1]),
    }
    (OUT_DIR / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(meta, ensure_ascii=False, indent=2))
    print("saved:", out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--download-only", action="store_true")
    ap.add_argument("--build", action="store_true")
    args = ap.parse_args()
    if not args.download_only and not args.build:
        ap.print_help()
        return
    if args.download_only:
        sel = list_selected()
        print("selected files:", len(sel))
        download(sel)
    if args.build:
        build()


if __name__ == "__main__":
    main()
