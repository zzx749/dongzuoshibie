"""视频检测任务线程管理：创建 / 停止 / 暂停 / 继续。"""
import threading
from dataclasses import dataclass

from app.workers.video_task import run_video_detection_task


@dataclass
class _Job:
    thread: threading.Thread
    stop: threading.Event
    pause: threading.Event


class DetectionTaskManager:
    def __init__(self) -> None:
        self._jobs: dict[int, _Job] = {}
        self._lock = threading.Lock()

    def start(self, task_id: int) -> None:
        with self._lock:
            if task_id in self._jobs:
                return
            stop = threading.Event()
            pause = threading.Event()
            t = threading.Thread(
                target=run_video_detection_task,
                args=(task_id, stop, pause),
                daemon=True,
            )
            t.start()
            self._jobs[task_id] = _Job(t, stop, pause)

    def stop(self, task_id: int) -> None:
        job = self._jobs.get(task_id)
        if job is not None:
            job.stop.set()
            job.pause.clear()
            job.thread.join(timeout=3)
            self._jobs.pop(task_id, None)

    def pause(self, task_id: int) -> bool:
        job = self._jobs.get(task_id)
        if job is None:
            return False
        job.pause.set()
        return True

    def resume(self, task_id: int) -> bool:
        job = self._jobs.get(task_id)
        if job is None:
            return False
        job.pause.clear()
        return True

    def is_active(self, task_id: int) -> bool:
        return task_id in self._jobs


detection_task_manager = DetectionTaskManager()
