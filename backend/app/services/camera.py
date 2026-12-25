"""摄像头资源管理器：为实时预览流维护已打开的摄像头并安全释放。"""
import threading

import cv2

from app.services.video_source import CameraVideoSource


class CameraManager:
    def __init__(self) -> None:
        self._sources: dict[int, CameraVideoSource] = {}
        self._locks: dict[int, threading.Lock] = {}

    def open(self, index: int) -> CameraVideoSource:
        """打开摄像头（已打开则复用）。"""
        if index in self._sources:
            return self._sources[index]
        src = CameraVideoSource(index)
        src.open()
        self._sources[index] = src
        self._locks.setdefault(index, threading.Lock())
        return src

    def is_open(self, index: int) -> bool:
        return index in self._sources

    def read_jpeg(self, index: int) -> tuple[bytes, dict] | None:
        """读取一帧并编码为 JPEG；失败返回 None。"""
        src = self._sources.get(index)
        if src is None:
            return None
        lock = self._locks.get(index)
        with lock:
            frame = src.read()
            if frame is None:
                return None
            ok, buf = cv2.imencode(".jpg", frame.image, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
            if not ok:
                return None
            return buf.tobytes(), {"width": frame.width, "height": frame.height}

    def close(self, index: int) -> None:
        """释放指定摄像头资源。"""
        src = self._sources.pop(index, None)
        lock = self._locks.pop(index, None)
        if src is None:
            return
        if lock is not None:
            with lock:
                src.close()
        else:
            src.close()

    def close_all(self) -> None:
        for idx in list(self._sources.keys()):
            self.close(idx)


camera_manager = CameraManager()
