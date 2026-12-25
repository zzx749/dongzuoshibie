"""摄像头录制服务：后台线程读摄像头帧并写入 MP4。

- 每个摄像头同一时间只允许一个录制会话
- 启动录制前自动释放该摄像头的预览占用（DSHOW 独占）
- 录制过程先写入临时 mp4v 文件，停止后用 ffmpeg(libx264) 转码为 H.264 MP4（浏览器可播放）；
  若转码不可用则保留 mp4v 文件兜底
- 录制过程中保留最新一帧 JPEG 供前端预览；停止后由接口登记为视频源（可在视频检测中分析）
"""
import shutil
import subprocess
import threading
import time
from pathlib import Path

import cv2

from app.services import storage
from app.services.camera import camera_manager
from app.services.video_source import CameraVideoSource, VideoSourceError


def _ffmpeg_exe() -> str | None:
    """优先使用 imageio-ffmpeg 自带的 ffmpeg（含 libx264），其次系统 PATH。"""
    try:
        import imageio_ffmpeg  # type: ignore

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return exe
    except Exception:  # noqa: BLE001
        pass
    return shutil.which("ffmpeg")


def transcode_to_h264(src: Path, dst: Path, timeout: float = 120.0) -> bool:
    """把 mp4v 录像转码为 H.264 MP4（yuv420p + faststart，浏览器 <video> 可播放）。"""
    exe = _ffmpeg_exe()
    if not exe:
        return False
    cmd = [
        exe,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(src),
        "-an",
        "-vf",
        "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(dst),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except Exception:  # noqa: BLE001
        return False
    return proc.returncode == 0 and dst.exists() and dst.stat().st_size > 0


class RecordingSession:
    def __init__(self, index: int) -> None:
        self.index = index
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._latest_jpeg: bytes = b""
        self._src: CameraVideoSource | None = None
        self.writer: cv2.VideoWriter | None = None
        self.path = None
        self.width: int | None = None
        self.height: int | None = None
        self.fps: float | None = None
        self.frames = 0
        self.started_at: float | None = None
        self.error: str | None = None

    @property
    def recording(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        src = CameraVideoSource(self.index)
        src.open()
        meta = src.metadata()
        self._src = src
        self.width = meta.width or 640
        self.height = meta.height or 480
        self.fps = meta.fps or 25.0
        self.path = storage.build_stored_path("record.mp4")
        # 先写临时 mp4v（OpenCV 自带编码器最稳定），停止后统一转码为 H.264
        self._raw_path = self.path.with_name(self.path.stem + ".raw.mp4")
        writer = cv2.VideoWriter(
            str(self._raw_path), cv2.VideoWriter_fourcc(*"mp4v"), float(self.fps), (int(self.width), int(self.height))
        )
        if not writer.isOpened():
            writer.release()
            src.close()
            raise VideoSourceError("无法创建视频编码器")
        self.writer = writer
        self.started_at = time.time()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            while not self._stop.is_set():
                frame = self._src.read()
                if frame is None:
                    self.error = "摄像头读取失败"
                    break
                self.writer.write(frame.image)
                ok, buf = cv2.imencode(".jpg", frame.image, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
                if ok:
                    with self._lock:
                        self._latest_jpeg = buf.tobytes()
                self.frames += 1
        except Exception as exc:  # noqa: BLE001
            self.error = str(exc)
        finally:
            try:
                self.writer.release()
            except Exception:  # noqa: BLE001
                pass
            try:
                self._src.close()
            except Exception:  # noqa: BLE001
                pass

    def latest_frame(self) -> bytes | None:
        with self._lock:
            return self._latest_jpeg or None

    def status(self) -> dict:
        dur = round(time.time() - self.started_at, 2) if (self.started_at and self.recording) else (
            round(self.frames / self.fps, 2) if self.fps else 0.0
        )
        return {
            "recording": self.recording,
            "device_index": self.index,
            "frames": self.frames,
            "seconds": dur,
            "width": self.width,
            "height": self.height,
            "fps": self.fps,
            "error": self.error,
        }

    def stop(self) -> dict:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._thread = None
        duration = round(self.frames / self.fps, 3) if (self.fps and self.fps > 0) else 0.0
        raw = self._raw_path
        codec = "mp4v"
        if self.frames > 0 and raw.exists() and raw.stat().st_size > 0:
            # 转码为 H.264（浏览器可播放）；失败则保留 mp4v 原文件
            if transcode_to_h264(raw, self.path):
                raw.unlink(missing_ok=True)
                codec = "h264"
            else:
                raw.replace(self.path)
                codec = "mp4v"
        else:
            raw.unlink(missing_ok=True)
        return {
            "path": str(self.path),
            "frames": self.frames,
            "width": self.width,
            "height": self.height,
            "fps": self.fps,
            "duration": duration,
            "codec": codec,
            "error": self.error,
        }


class CameraRecorder:
    def __init__(self) -> None:
        self._sessions: dict[int, RecordingSession] = {}
        self._lock = threading.Lock()

    def start(self, index: int) -> RecordingSession:
        with self._lock:
            s = self._sessions.get(index)
            if s is not None and s.recording:
                raise VideoSourceError(f"摄像头 {index} 正在录制中")
            if camera_manager.is_open(index):
                camera_manager.close(index)  # 释放预览对摄像头的占用
            session = RecordingSession(index)
            session.start()
            self._sessions[index] = session
            return session

    def stop(self, index: int) -> dict | None:
        with self._lock:
            session = self._sessions.pop(index, None)
        if session is None:
            return None
        return session.stop()

    def status(self, index: int) -> dict:
        session = self._sessions.get(index)
        return session.status() if session is not None else {"recording": False, "device_index": index}

    def latest_frame(self, index: int) -> bytes | None:
        session = self._sessions.get(index)
        return session.latest_frame() if session is not None else None


camera_recorder = CameraRecorder()
