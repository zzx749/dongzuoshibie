"""护理动作分类器基础设施（7.3）：GRU / 1D-TCN，模型文件存在才可用。

没有经过真实标注数据训练的模型时，is_available()=False，推理接口必须明确返回"模型未训练"，
不得输出随机/规则伪造的动作识别结果。
"""
import json
from pathlib import Path

import torch
import torch.nn as nn

from app.core.config import settings

# V1 动作类别（含 UNKNOWN）
ACTION_CLASSES = [
    "ASSIST_STAND",     # 起身协助
    "ASSIST_WALK",      # 行走协助
    "ASSIST_TRANSFER",  # 转移协助
    "ADJUST_SITTING",   # 坐姿调整
    "ASSIST_TURN",      # 翻身协助
    "UNKNOWN",          # 无法判定
]
ACTION_LABELS = {
    "ASSIST_STAND": "起身协助",
    "ASSIST_WALK": "行走协助",
    "ASSIST_TRANSFER": "转移协助",
    "ADJUST_SITTING": "坐姿调整",
    "ASSIST_TURN": "翻身协助",
    "UNKNOWN": "无法判定",
}

# 公开数据原型（HHI-Assist）类别标签——仅作原型演示，非 V1 正式类别
PROTOTYPE_LABELS = {
    "ASSIST_STAND_FULL": "起身协助·全身辅助",
    "ASSIST_STAND_HUG": "起身协助·前扶环抱",
    "ASSIST_STAND_SIDE": "起身协助·侧扶",
    "ASSIST_STAND_LEVER": "起身协助·杠杆扶助",
}
PROTOTYPE_NOTE = "原型模型（HHI-Assist 公开 mocap 数据，仅覆盖起身协助扶助方式；非 V1 正式护理动作模型）"

_MODEL_DIR = settings.action_model_dir if settings.action_model_dir else settings.model_dir
MODEL_PATH = _MODEL_DIR / "action_classifier.pt"
META_PATH = _MODEL_DIR / "action_classifier.json"
DEFAULT_CONF_THRESHOLD = 0.6


class GRUClassifier(nn.Module):
    def __init__(self, input_dim: int, hidden: int = 64, num_classes: int = len(ACTION_CLASSES)):
        super().__init__()
        self.gru = nn.GRU(input_dim, hidden, num_layers=2, batch_first=True, bidirectional=False)
        self.head = nn.Linear(hidden, num_classes)

    def forward(self, x):  # x: [B, T, D]
        out, _ = self.gru(x)
        return self.head(out[:, -1, :])


class TCNClassifier(nn.Module):
    """轻量 1D-TCN（因果卷积 + 残差）。"""

    def __init__(self, input_dim: int, channels: int = 64, num_classes: int = len(ACTION_CLASSES), dilations=(1, 2, 4)):
        super().__init__()
        layers = []
        c_in = input_dim
        for d in dilations:
            layers.append(nn.Conv1d(c_in, channels, kernel_size=3, padding=d, dilation=d))
            layers.append(nn.ReLU())
            layers.append(nn.BatchNorm1d(channels))
            c_in = channels
        self.net = nn.Sequential(*layers)
        self.head = nn.Linear(channels, num_classes)

    def forward(self, x):  # x: [B, T, D]
        h = self.net(x.transpose(1, 2))  # [B, C, T]
        h = h.mean(dim=-1)
        return self.head(h)


def build_model(arch: str, input_dim: int, num_classes: int = len(ACTION_CLASSES)) -> nn.Module:
    if arch == "gru":
        return GRUClassifier(input_dim, num_classes=num_classes)
    if arch == "tcn":
        return TCNClassifier(input_dim, num_classes=num_classes)
    raise ValueError(f"unknown arch: {arch}")


class ActionClassifier:
    """进程内单例：仅当存在经真实数据训练并保存的模型文件时才可用。"""

    def __init__(self) -> None:
        self._model: nn.Module | None = None
        self._meta: dict | None = None
        self._device = "cpu"

    def _read_meta(self) -> dict | None:
        if META_PATH.exists():
            try:
                return json.loads(META_PATH.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                return None
        return None

    @property
    def is_available(self) -> bool:
        return MODEL_PATH.exists() and self._read_meta() is not None

    def load(self) -> nn.Module:
        if self._model is not None:
            return self._model
        if not self.is_available:
            raise RuntimeError("MODEL_NOT_TRAINED")
        meta = self._read_meta()
        assert meta is not None
        model = build_model(meta["arch"], meta["input_dim"], meta.get("num_classes", len(ACTION_CLASSES)))
        state = torch.load(str(MODEL_PATH), map_location="cpu")
        model.load_state_dict(state)
        model.eval()
        self._model = model
        self._meta = meta
        return model

    def predict(self, features, conf_threshold: float = DEFAULT_CONF_THRESHOLD):
        """features: np.ndarray [T, D] → (class_code, confidence, probs)。低置信 → UNKNOWN。"""
        model = self.load()
        meta = self._meta or {}
        classes = meta.get("classes", ACTION_CLASSES)
        x = torch.tensor(features, dtype=torch.float32).unsqueeze(0)
        if x.shape[-1] != meta.get("input_dim"):
            raise ValueError(f"特征维度不匹配: {x.shape[-1]} != {meta.get('input_dim')}")
        with torch.no_grad():
            logits = model(x)
            probs = torch.softmax(logits, dim=-1)[0].cpu().numpy()
        idx = int(probs.argmax())
        conf = float(probs[idx])
        label = classes[idx]
        if conf < conf_threshold or label == "UNKNOWN":
            return "UNKNOWN", round(conf, 4), [round(float(p), 4) for p in probs]
        return label, round(conf, 4), [round(float(p), 4) for p in probs]

    def status(self) -> dict:
        meta = self._read_meta()
        available = self.is_available
        is_proto = bool(meta and meta.get("prototype"))
        labels = {**ACTION_LABELS, **PROTOTYPE_LABELS} if is_proto else dict(ACTION_LABELS)
        if not available:
            message = "动作分类模型尚未训练（需真实标注数据训练与验证后启用）"
        elif is_proto:
            message = PROTOTYPE_NOTE
        else:
            message = None
        return {
            "available": available,
            "prototype": is_proto,
            "model_path": str(MODEL_PATH),
            "model_version": meta.get("model_version") if meta else None,
            "dataset_version": meta.get("dataset_version") if meta else None,
            "arch": meta.get("arch") if meta else None,
            "classes": meta.get("classes", ACTION_CLASSES) if meta else ACTION_CLASSES,
            "labels": labels,
            "conf_threshold": DEFAULT_CONF_THRESHOLD,
            "metrics": meta.get("metrics") if meta else None,
            "message": message,
        }


action_classifier = ActionClassifier()
