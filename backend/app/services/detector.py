"""YOLO 人员检测服务。

- 懒加载 yolov8n.pt（首次自动下载到 storage/models）
- CUDA GPU 推理，CPU 回退时明确标记设备
- 只过滤 COCO person 类（class_id=0），不做护工/老人身份识别
- 模型实例复用，不逐帧重新加载
- 输出统一 DetectionResult 结构，供跟踪模块直接使用
"""
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import torch
from ultralytics import YOLO

from app.core.config import settings


class DetectorError(Exception):
    pass


@dataclass
class Detection:
    class_id: int
    class_name: str
    confidence: float
    bbox: tuple[int, int, int, int]  # (x1, y1, x2, y2)
    track_id: int | None = None


@dataclass
class DetectionResult:
    person_count: int
    detections: list[Detection]
    inference_ms: float
    device: str
    image_width: int
    image_height: int


class PersonDetector:
    def __init__(self) -> None:
        self._model: YOLO | None = None
        self._lock = threading.Lock()
        self._device: str | None = None
        self._gpu_name: str | None = None
        self._half = False
        self._load_error: str | None = None
        self._cuda_available = torch.cuda.is_available()
        self._model_path: Path = settings.model_path()

    # ------------------------------------------------------------------
    # 属性
    # ------------------------------------------------------------------
    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    @property
    def device(self) -> str | None:
        return self._device

    def _resolve_device(self) -> str:
        """根据配置与 CUDA 可用性确定推理设备。"""
        cfg = settings.device.lower()
        if cfg.startswith("cuda") and torch.cuda.is_available():
            return "cuda:0"
        if cfg == "cpu":
            return "cpu"
        # 配置为 cuda 但不可用，或未指定 → 明确回退 CPU 并标记
        return "cuda:0" if torch.cuda.is_available() else "cpu"

    # ------------------------------------------------------------------
    # 加载
    # ------------------------------------------------------------------
    def ensure_loaded(self) -> None:
        """加载模型（幂等）；失败抛 DetectorError 并记录明确原因。"""
        if self._model is not None:
            return
        with self._lock:
            if self._model is not None:
                return
            try:
                if not self._model_path.exists():
                    raise DetectorError(
                        f"模型文件不存在: {self._model_path}。"
                        "请确认 yolov8n.pt 已下载到 storage/models（首次运行应自动下载）。"
                    )
                model = YOLO(str(self._model_path))
                device = self._resolve_device()
                model.to(device)
                self._device = device
                if device.startswith("cuda"):
                    self._gpu_name = torch.cuda.get_device_name(0)
                    if settings.model_half:
                        try:
                            model.half()
                            self._half = True
                        except Exception:  # noqa: BLE001
                            self._half = False
                # 预热一次，编译 CUDA 内核，避免首帧耗时失真
                model.predict(
                    source=np.zeros((320, 320, 3), np.uint8),
                    conf=settings.conf_threshold,
                    imgsz=settings.model_imgsz,
                    device=device,
                    verbose=False,
                )
                self._model = model
            except DetectorError as exc:
                self._load_error = str(exc)
                raise
            except Exception as exc:  # noqa: BLE001
                self._load_error = str(exc)
                raise DetectorError(f"模型加载失败: {exc}") from exc

    # ------------------------------------------------------------------
    # 推理
    # ------------------------------------------------------------------
    def detect(self, image_bgr) -> DetectionResult:
        """单帧人员检测。image_bgr 为 OpenCV BGR 图像。"""
        self.ensure_loaded()
        model = self._model
        assert model is not None
        device = self._device or "cpu"
        h, w = image_bgr.shape[:2]

        t0 = time.perf_counter()
        res = model.predict(
            source=image_bgr,
            conf=settings.conf_threshold,
            imgsz=settings.model_imgsz,
            device=device,
            verbose=False,
        )[0]
        ms = (time.perf_counter() - t0) * 1000

        detections: list[Detection] = []
        boxes = res.boxes.xyxy.tolist()
        classes = res.boxes.cls.tolist()
        confs = res.boxes.conf.tolist()
        for b, c, s in zip(boxes, classes, confs):
            if int(c) == 0:  # person
                x1, y1, x2, y2 = (int(round(v)) for v in b)
                detections.append(
                    Detection(
                        class_id=0,
                        class_name="person",
                        confidence=round(float(s), 4),
                        bbox=(x1, y1, x2, y2),
                    )
                )
        return DetectionResult(
            person_count=len(detections),
            detections=detections,
            inference_ms=round(ms, 2),
            device=device,
            image_width=w,
            image_height=h,
        )

    # ------------------------------------------------------------------
    # 状态
    # ------------------------------------------------------------------
    def status(self) -> dict:
        return {
            "model_path": str(self._model_path),
            "model_exists": self._model_path.exists(),
            "loaded": self._model is not None,
            "device": self._device,
            "gpu_name": self._gpu_name,
            "cuda_available": self._cuda_available,
            "half": self._half,
            "conf_threshold": settings.conf_threshold,
            "imgsz": settings.model_imgsz,
            "load_error": self._load_error,
        }


# 全局单例：进程内复用模型，不重复加载
person_detector = PersonDetector()
