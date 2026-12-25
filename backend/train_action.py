"""护理动作分类训练脚本（7.3）：GRU / 1D-TCN，按人员/场景分组划分防数据泄漏。

数据格式（storage/action_dataset/clips.npz）：
  X: float32 [N, T, FEATURE_DIM]（action_features 窗口特征）
  y: int64 [N]（ACTION_CLASSES 下标）
  groups: str [N]（人员/场景/原始视频 分组 id）
附带 meta.json: {"dataset_version": "ds-v1.0"}

用法（backend 目录）：
  ../.venv/Scripts/python.exe train_action.py --arch gru --data ../storage/action_dataset/clips.npz
没有真实标注数据时，脚本不会伪造训练结果。
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402
import torch  # noqa: E402
import torch.nn as nn  # noqa: E402

from app.services.action_classifier import (  # noqa: E402
    ACTION_CLASSES,
    META_PATH,
    MODEL_PATH,
    build_model,
)


def grouped_split(groups: np.ndarray, seed: int = 42):
    """按 group 划分，避免同一人员/视频的片段同时进入训练与测试（防泄漏）。"""
    rng = np.random.default_rng(seed)
    uniq = np.unique(groups).astype(str)
    rng.shuffle(uniq)
    n = len(uniq)
    n_train = max(1, int(n * 0.7))
    n_val = max(1, int(n * 0.15))
    train_g = set(uniq[:n_train])
    val_g = set(uniq[n_train:n_train + n_val])
    test_g = set(uniq[n_train + n_val:])
    g = groups.astype(str)
    return (
        np.array([x in train_g for x in g]),
        np.array([x in val_g for x in g]),
        np.array([x in test_g for x in g]),
        (len(train_g), len(val_g), len(test_g)),
    )


def macro_f1(y_true, y_pred, n_classes):
    f1s = []
    for c in range(n_classes):
        tp = int(((y_pred == c) & (y_true == c)).sum())
        fp = int(((y_pred == c) & (y_true != c)).sum())
        fn = int(((y_pred != c) & (y_true == c)).sum())
        if tp == 0 and fp == 0 and fn == 0:
            continue
        f1s.append(2 * tp / (2 * tp + fp + fn) if (2 * tp + fp + fn) else 0.0)
    return float(np.mean(f1s)) if f1s else 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arch", choices=["gru", "tcn"], default="gru")
    ap.add_argument("--data", default=str(Path(__file__).resolve().parents[1] / "storage" / "action_dataset" / "clips.npz"))
    ap.add_argument("--epochs", type=int, default=30)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--model-version", default="v1.0")
    ap.add_argument("--dataset-version", default=None)
    ap.add_argument("--out-dir", default=None, help="模型输出目录（默认 storage/models；原型测试可指定目录）")
    ap.add_argument("--classes", default=None, help="逗号分隔的类别列表（默认使用 V1 ACTION_CLASSES；原型可覆盖）")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    out_dir = Path(args.out_dir) if args.out_dir else MODEL_PATH.parent
    model_out = out_dir / MODEL_PATH.name
    meta_out = out_dir / META_PATH.name
    classes = [c.strip() for c in args.classes.split(",")] if args.classes else list(ACTION_CLASSES)

    data_path = Path(args.data)
    if not data_path.exists():
        raise SystemExit(
            f"未找到训练数据: {data_path}\n"
            "需要真实标注的护理动作数据集（X/y/groups 的 npz）。没有真实标注数据时不能训练，也不能声称已实现护理动作识别。"
        )
    npz = np.load(data_path, allow_pickle=True)
    X = npz["X"].astype(np.float32)
    y = npz["y"].astype(np.int64)
    groups = npz["groups"]
    meta_file = data_path.parent / "meta.json"
    dataset_version = args.dataset_version or (
        json.loads(meta_file.read_text(encoding="utf-8")).get("dataset_version") if meta_file.exists() else "unknown"
    )
    n_classes = len(classes)
    input_dim = X.shape[-1]
    if int(y.max()) >= n_classes:
        raise SystemExit(f"数据标签越界: max(y)={int(y.max())} >= 类别数 {n_classes}")

    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    tr, va, te, gcounts = grouped_split(groups, args.seed)
    if tr.sum() == 0 or te.sum() == 0 or va.sum() == 0:
        raise SystemExit(f"分组划分后训练/验证/测试存在空集（groups={gcounts}），需更多不同分组的数据")
    print(f"数据: {len(X)} 片段, 特征维度 {input_dim}, 类别 {n_classes} | 分组(训练/验证/测试)={gcounts}")

    model = build_model(args.arch, input_dim, n_classes)
    opt = torch.optim.Adam(model.parameters(), lr=args.lr)
    loss_fn = nn.CrossEntropyLoss()

    Xtr = torch.tensor(X[tr]); ytr = torch.tensor(y[tr])
    Xva = torch.tensor(X[va]); yva = torch.tensor(y[va])
    Xte = torch.tensor(X[te]); yte = torch.tensor(y[te])

    best_val = -1.0
    best_state = None
    bs = args.batch_size
    for epoch in range(args.epochs):
        model.train()
        perm = torch.randperm(len(Xtr))
        for i in range(0, len(Xtr), bs):
            idx = perm[i:i + bs]
            opt.zero_grad()
            logits = model(Xtr[idx])
            loss = loss_fn(logits, ytr[idx])
            loss.backward()
            opt.step()
        model.eval()
        with torch.no_grad():
            va_pred = model(Xva).argmax(dim=-1).numpy()
        va_acc = float((va_pred == yva.numpy()).mean())
        if va_acc > best_val:
            best_val = va_acc
            best_state = {k: v.clone() for k, v in model.state_dict().items()}
        if (epoch + 1) % 5 == 0 or epoch == args.epochs - 1:
            print(f"epoch {epoch+1}/{args.epochs} | val_acc={va_acc:.3f}")
    if best_state is not None:
        model.load_state_dict(best_state)
    model.eval()
    with torch.no_grad():
        te_pred = model(Xte).argmax(dim=-1).numpy()
    test_acc = float((te_pred == yte.numpy()).mean())
    test_f1 = macro_f1(yte.numpy(), te_pred, n_classes)
    print(f"测试集: acc={test_acc:.3f} | macro-F1={test_f1:.3f}")

    out_dir.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), str(model_out))
    meta_out.write_text(json.dumps({
        "arch": args.arch,
        "input_dim": input_dim,
        "num_classes": n_classes,
        "classes": classes,
        "prototype": classes != list(ACTION_CLASSES),
        "model_version": args.model_version,
        "dataset_version": dataset_version,
        "metrics": {"test_acc": round(test_acc, 4), "test_macro_f1": round(test_f1, 4), "val_acc": round(best_val, 4)},
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"模型已保存: {model_out}\n元数据: {meta_out}")


if __name__ == "__main__":
    main()
