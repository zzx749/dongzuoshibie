"""摄像头实时检测会话：逐帧检测 + 绘制检测框 + MJPEG 帧队列 + 实时统计。

与视频文件检测复用同一个 PersonDetector 检测服务。
"""
import queue
import threading
import time

import cv2

from app.services.detector import person_detector
from app.services.tracker import PersonTracker
from app.services.video_source import CameraVideoSource, VideoSourceError
from app.services.visualize import draw_detections


class CameraDetectionSession:
    def __init__(self, index: int) -> None:
        self.index = index
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._queue: queue.Queue[bytes] = queue.Queue(maxsize=4)
        self._start_ts = 0.0
        self._tracker: PersonTracker | None = None
        self.stats: dict = {
            "device_index": index,
            "running": False,
            "frames": 0,
            "persons": 0,
            "last_person_count": 0,
            "current_tracks": 0,
            "total_tracks": 0,
            "track_ids": [],
            "last_inference_ms": 0.0,
            "avg_inference_ms": 0.0,
            "fps": 0.0,
            "device": None,
            "error": None,
        }

    # ------------------------------------------------------------------
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.is_running():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        src: CameraVideoSource | None = None
        try:
            src = CameraVideoSource(self.index)
            src.open()
            person_detector.ensure_loaded()
            self._tracker = PersonTracker(frame_rate=30)  # 每个会话独立跟踪器
            self.stats["device"] = person_detector.device
            self.stats["running"] = True
            self.stats["error"] = None
            self._start_ts = time.monotonic()
            n = 0
            sum_ms = 0.0
            none_count = 0
            while not self._stop.is_set():
                frame = src.read()
                if frame is None:
                    # 偶发丢帧跳过继续，持续失败才报错
                    none_count += 1
                    if none_count > 100:
                        self.stats["error"] = "摄像头读取持续失败"
                        break
                    time.sleep(0.02)
                    continue
                none_count = 0
                t0 = time.perf_counter()
                result = person_detector.detect(frame.image)
                ms = (time.perf_counter() - t0) * 1000
                tracked = self._tracker.update(result, frame.frame_index, frame.timestamp, frame.image)
                annotated = draw_detections(frame.image, tracked)
                ok, buf = cv2.imencode(
                    ".jpg", annotated, [int(cv2.IMWRITE_JPEG_QUALITY), 80]
                )
                if not ok:
                    continue
                # 队列满则丢弃最旧帧，保持实时性
                if self._queue.full():
                    try:
                        self._queue.get_nowait()
                    except queue.Empty:
                        pass
                self._queue.put(buf.tobytes())

                n += 1
                sum_ms += ms
                self.stats["frames"] = n
                self.stats["persons"] += result.person_count
                self.stats["last_person_count"] = result.person_count
                self.stats["current_tracks"] = len(self._tracker.current_ids)
                self.stats["total_tracks"] = len(self._tracker.seen_ids)
                self.stats["track_ids"] = self._tracker.current_ids
                self.stats["last_inference_ms"] = round(ms, 2)
                self.stats["avg_inference_ms"] = round(sum_ms / n, 2)
                self.stats["fps"] = round(n / (time.monotonic() - self._start_ts), 2)
        except VideoSourceError as exc:
            self.stats["error"] = str(exc)
        except Exception as exc:  # noqa: BLE001
            self.stats["error"] = str(exc)
        finally:
            if src is not None:
                src.close()
            self._tracker = None  # 释放跟踪器
            self.stats["running"] = False

    def get_frame(self, timeout: float = 1.0) -> bytes | None:
        try:
            return self._queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3)
        self._thread = None
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        self.stats["running"] = False


class CameraDetectManager:
    def __init__(self) -> None:
        self._sessions: dict[int, CameraDetectionSession] = {}
        self._lock = threading.Lock()

    def get_or_start(self, index: int) -> CameraDetectionSession:
        with self._lock:
            session = self._sessions.get(index)
            if session is None:
                session = CameraDetectionSession(index)
                self._sessions[index] = session
        if not session.is_running():
            session.start()
        return session

    def stats(self, index: int) -> dict | None:
        session = self._sessions.get(index)
        return session.stats if session else None

    def stop(self, index: int) -> None:
        with self._lock:
            session = self._sessions.pop(index, None)
        if session is not None:
            session.stop()


camera_detect_manager = CameraDetectManager()
