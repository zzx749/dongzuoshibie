"""统一视频源抽象：本地文件 / 摄像头，逐帧读取，预留 AI 推理接入点。

- FileVideoSource / CameraVideoSource 均实现 VideoSource 抽象
- read() 输出标准 Frame（frame_index / timestamp / image / width / height）
- 不将所有帧一次性加载到内存，按需逐帧读取
"""
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

import cv2


class VideoSourceError(Exception):
    """视频源打开/读取失败。"""


@dataclass
class Frame:
    frame_index: int
    timestamp: float  # 秒
    image: Any  # BGR ndarray
    width: int
    height: int


@dataclass
class VideoMetadata:
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    frame_count: int | None = None
    duration: float | None = None  # 秒
    format: str | None = None
    file_size: int | None = None


class VideoSource(ABC):
    """统一视频源抽象。"""

    kind: str = "file"

    @abstractmethod
    def open(self) -> "VideoSource": ...

    @abstractmethod
    def read(self) -> Frame | None:
        """读取下一帧；到达末尾返回 None。"""

    @abstractmethod
    def seek(self, time_sec: float) -> bool:
        """按时间定位（摄像头不支持，返回 False）。"""

    @abstractmethod
    def close(self) -> None: ...

    @abstractmethod
    def metadata(self) -> VideoMetadata: ...

    def process(self, frame: Frame) -> dict:
        """预留：后续检测/跟踪/动作识别流水线在此接入。"""
        raise NotImplementedError("AI 推理流水线将在后续阶段实现")

    def __enter__(self) -> "VideoSource":
        return self.open()

    def __exit__(self, *exc) -> None:
        self.close()


class FileVideoSource(VideoSource):
    kind = "file"

    def __init__(self, path: str):
        self.path = path
        self._cap: cv2.VideoCapture | None = None
        self._frame_index = -1

    def open(self) -> "FileVideoSource":
        self._cap = cv2.VideoCapture(self.path)
        if not self._cap.isOpened():
            self._cap = None
            raise VideoSourceError(f"无法打开或解码视频: {self.path}")
        return self

    def read(self) -> Frame | None:
        if self._cap is None:
            raise VideoSourceError("视频源未打开")
        ok, image = self._cap.read()
        if not ok or image is None:
            return None
        self._frame_index += 1
        ts = self._cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
        h, w = image.shape[:2]
        return Frame(self._frame_index, ts, image, w, h)

    def seek(self, time_sec: float) -> bool:
        if self._cap is None:
            raise VideoSourceError("视频源未打开")
        ok = self._cap.set(cv2.CAP_PROP_POS_MSEC, time_sec * 1000.0)
        if ok:
            self._frame_index = -1
        return ok

    def close(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    def metadata(self) -> VideoMetadata:
        if self._cap is None:
            raise VideoSourceError("视频源未打开")
        w = int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        h = int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        fps = _positive_or_none(self._cap.get(cv2.CAP_PROP_FPS))
        fc = int(self._cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        fmt = self.path.rsplit(".", 1)[-1].lower() if "." in self.path else None
        duration = (fc / fps) if fps is not None and fps > 0 and fc > 0 else None
        return VideoMetadata(
            width=w or None,
            height=h or None,
            fps=fps,
            frame_count=fc or None,
            duration=duration,
            format=fmt,
        )


class CameraVideoSource(VideoSource):
    kind = "camera"

    def __init__(self, index: int):
        self.index = index
        self._cap: cv2.VideoCapture | None = None
        self._start_ts: float = 0.0
        self._frame_index = -1

    def open(self) -> "CameraVideoSource":
        # Windows 下用 DSHOW 后端，打开与释放更快、更稳
        self._cap = cv2.VideoCapture(self.index, cv2.CAP_DSHOW)
        if not self._cap.isOpened():
            self._cap = None
            raise VideoSourceError(f"无法打开摄像头设备 {self.index}")
        # 预热，等待设备就绪
        for _ in range(3):
            self._cap.read()
        self._start_ts = time.monotonic()
        return self

    def read(self) -> Frame | None:
        if self._cap is None:
            raise VideoSourceError("摄像头未打开")
        ok, image = self._cap.read()
        if not ok or image is None:
            return None
        self._frame_index += 1
        ts = time.monotonic() - self._start_ts
        h, w = image.shape[:2]
        return Frame(self._frame_index, ts, image, w, h)

    def seek(self, time_sec: float) -> bool:
        return False  # 摄像头不支持按时间定位

    def close(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    def measure_fps(self, max_frames: int = 20, max_seconds: float = 0.8) -> float | None:
        """实测采集帧率：部分后端（如 DSHOW）CAP_PROP_FPS 返回 -1/0 时作为回退。"""
        if self._cap is None:
            return None
        n = 0
        t0 = time.perf_counter()
        while n < max_frames and (time.perf_counter() - t0) < max_seconds:
            ok, _ = self._cap.read()
            if not ok:
                break
            n += 1
        dt = time.perf_counter() - t0
        if n >= 2 and dt > 0:
            return round(n / dt, 1)
        return None

    def metadata(self) -> VideoMetadata:
        if self._cap is None:
            raise VideoSourceError("摄像头未打开")
        w = int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        h = int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        fps = _positive_or_none(self._cap.get(cv2.CAP_PROP_FPS))
        if fps is None:
            fps = self.measure_fps()
        return VideoMetadata(width=w or None, height=h or None, fps=fps)


def open_source(source: str | int, kind: str = "file") -> VideoSource:
    """工厂方法：按 kind 返回文件或摄像头视频源。"""
    if kind == "camera":
        return CameraVideoSource(int(source))
    return FileVideoSource(str(source))


def probe_video(path: str) -> VideoMetadata:
    """探测本地视频：校验可解码、内容非空，返回元数据。"""
    src = FileVideoSource(path)
    try:
        src.open()
        first = src.read()
        if first is None:
            raise VideoSourceError(f"视频内容为空或无法解码: {path}")
        meta = src.metadata()
        meta.file_size = _file_size(path)
        return meta
    finally:
        src.close()


def probe_camera(index: int) -> dict | None:
    """探测单个摄像头是否可用并返回参数；不可用返回 None。"""
    src = CameraVideoSource(index)
    try:
        src.open()
        meta = src.metadata()
        ok = src.read() is not None
        return {
            "device_index": index,
            "available": ok,
            "width": meta.width,
            "height": meta.height,
            "fps": meta.fps,
        }
    except VideoSourceError:
        return None
    finally:
        src.close()


def _positive_or_none(value: float) -> float | None:
    """OpenCV 对无效参数可能返回 0 或负数，统一归一为 None。"""
    v = float(value)
    return v if v > 0 else None


def _file_size(path: str) -> int | None:
    import os

    try:
        return os.path.getsize(path)
    except OSError:
        return None
