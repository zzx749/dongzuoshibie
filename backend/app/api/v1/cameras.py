"""摄像头接口：设备探测 / 测试帧 / 实时预览流 / 停止释放 / 录制。"""
import asyncio
import base64
from datetime import datetime
from pathlib import Path

import anyio
import cv2
from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.models import VideoSource
from app.schemas.video_source import VideoSourceOut
from app.services.camera import camera_manager
from app.services.camera_detect import camera_detect_manager
from app.services.camera_recorder import camera_recorder
from app.services.video_source import CameraVideoSource, VideoSourceError, probe_camera, probe_video

router = APIRouter(prefix="/api/cameras", tags=["cameras"])

FRAME_BOUNDARY = b"--frame\r\nContent-Type: image/jpeg\r\n\r\n"


class CameraTestIn(BaseModel):
    device_index: int = 0


@router.get("")
def list_cameras():
    """探测本机可用摄像头设备。"""
    devices = []
    for i in range(settings.camera_probe_max):
        info = probe_camera(i)
        if info and info.get("available"):
            devices.append(info)
    return {"count": len(devices), "devices": devices}


@router.post("/test")
def test_camera(body: CameraTestIn):
    """打开指定摄像头，返回真实一帧 + 设备参数。"""
    index = body.device_index
    src = CameraVideoSource(index)
    try:
        src.open()
        meta = src.metadata()
        frame = src.read()
        if frame is None:
            raise HTTPException(400, f"摄像头设备 {index} 无法获取画面")
        ok, buf = cv2.imencode(".jpg", frame.image, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
        if not ok:
            raise HTTPException(500, "图像编码失败")
        return {
            "device_index": index,
            "width": meta.width,
            "height": meta.height,
            "fps": meta.fps,
            "image_base64": "data:image/jpeg;base64,"
            + base64.b64encode(buf.tobytes()).decode("ascii"),
        }
    except VideoSourceError as exc:
        raise HTTPException(400, str(exc)) from exc
    finally:
        src.close()


@router.get("/{index}/preview")
async def camera_preview(index: int):
    """MJPEG 实时预览流；客户端断开或调用 stop 后自动释放摄像头。"""
    try:
        camera_manager.open(index)
    except VideoSourceError as exc:
        raise HTTPException(400, str(exc)) from exc

    async def generate():
        try:
            misses = 0
            while True:
                if not camera_manager.is_open(index):
                    break  # 已被 stop 释放
                jpeg, _meta = await anyio.to_thread.run_sync(camera_manager.read_jpeg, index)
                if jpeg is None:
                    # 偶发丢帧（USB 摄像头常见）跳过继续，持续无帧才判定异常
                    misses += 1
                    if misses >= 30:  # 约 1.5s 无帧
                        break
                    await asyncio.sleep(0.05)
                    continue
                misses = 0
                yield FRAME_BOUNDARY + jpeg + b"\r\n"
                await asyncio.sleep(0)
        finally:
            camera_manager.close(index)

    return StreamingResponse(
        generate(),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


@router.post("/{index}/stop")
def camera_stop(index: int):
    """停止预览并释放摄像头资源。"""
    camera_manager.close(index)
    return {"ok": True, "device_index": index}


@router.post("/{index}/start")
def camera_start(index: int):
    """打开摄像头（供前端单帧轮询使用）。"""
    try:
        camera_manager.open(index)
    except VideoSourceError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "device_index": index, "open": True}


@router.get("/{index}/frame")
def camera_frame(index: int):
    """读取最新一帧 JPEG（前端 Canvas 轮询，兼容性优于 img MJPEG 流）。"""
    if not camera_manager.is_open(index):
        raise HTTPException(400, f"摄像头设备 {index} 未打开，请先调用 /start")
    jpeg, meta = camera_manager.read_jpeg(index)
    if jpeg is None:
        raise HTTPException(500, "摄像头读取失败")
    return Response(
        content=jpeg,
        media_type="image/jpeg",
        headers={"X-Frame-Width": str(meta["width"]), "X-Frame-Height": str(meta["height"])},
    )


@router.get("/{index}/detect-frame")
def camera_detect_frame(index: int):
    """读取摄像头检测会话的最新标注帧 JPEG（Canvas 轮询）。"""
    session = camera_detect_manager.get_or_start(index)
    if session.stats.get("error"):
        raise HTTPException(400, session.stats["error"])
    jpeg = session.get_frame(timeout=0.3)
    if jpeg is None:
        return Response(status_code=204)  # 暂无帧，客户端稍后重试
    return Response(content=jpeg, media_type="image/jpeg")


@router.get("/{index}/detect")
async def camera_detect(index: int):
    """摄像头实时人员检测：MJPEG 标注流（真实检测框 + 置信度）。"""
    session = camera_detect_manager.get_or_start(index)
    if session.stats.get("error"):
        raise HTTPException(400, session.stats["error"])

    async def generate():
        try:
            while True:
                jpeg = await asyncio.to_thread(session.get_frame, 1.0)
                if jpeg is None and not session.is_running():
                    break
                if jpeg is None:
                    continue
                yield FRAME_BOUNDARY + jpeg + b"\r\n"
                await asyncio.sleep(0)
        finally:
            camera_detect_manager.stop(index)

    return StreamingResponse(
        generate(),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


@router.get("/{index}/detect-stats")
def camera_detect_stats(index: int):
    """摄像头检测实时统计（人数 / 推理耗时 / FPS）。"""
    stats = camera_detect_manager.stats(index)
    if stats is None:
        return {"device_index": index, "running": False}
    return stats


@router.post("/{index}/detect-stop")
def camera_detect_stop(index: int):
    """停止摄像头检测并释放摄像头与推理资源。"""
    camera_detect_manager.stop(index)
    return {"ok": True, "device_index": index}


# ----------------------------- 摄像头录制 -----------------------------
@router.post("/{index}/record/start")
def camera_record_start(index: int):
    """开始录制摄像头视频（H.264 优先；会自动释放该摄像头的预览占用）。"""
    try:
        session = camera_recorder.start(index)
    except VideoSourceError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {
        "recording": True,
        "device_index": index,
        "width": session.width,
        "height": session.height,
        "fps": session.fps,
    }


@router.get("/{index}/record/status")
def camera_record_status(index: int):
    """录制状态（是否录制中、已录帧数、时长、分辨率、帧率）。"""
    return camera_recorder.status(index)


@router.get("/{index}/record/frame")
def camera_record_frame(index: int):
    """录制过程中的最新一帧 JPEG（供页面实时预览）。"""
    jpeg = camera_recorder.latest_frame(index)
    if jpeg is None:
        raise HTTPException(404, "暂无录制画面")
    return Response(content=jpeg, media_type="image/jpeg")


@router.post("/{index}/record/stop", response_model=VideoSourceOut)
def camera_record_stop(index: int, db: Session = Depends(get_db)):
    """停止录制：校验视频文件并登记为视频源（可在「视频检测」等页面分析）。"""
    info = camera_recorder.stop(index)
    if info is None:
        raise HTTPException(400, f"摄像头 {index} 当前未在录制")
    path = Path(info["path"])
    if info["frames"] == 0 or not path.exists():
        path.unlink(missing_ok=True)
        detail = "录制失败：未采集到有效画面"
        if info.get("error"):
            detail += f"（{info['error']}）"
        raise HTTPException(400, detail)
    try:
        meta = probe_video(str(path))
    except VideoSourceError as exc:
        path.unlink(missing_ok=True)
        raise HTTPException(400, f"录制文件校验失败：{exc}") from exc
    name = "摄像头录像_" + datetime.now().strftime("%Y%m%d_%H%M%S")
    vs = VideoSource(
        name=name,
        source_type="file",
        path=str(path),
        width=meta.width or info["width"],
        height=meta.height or info["height"],
        fps=meta.fps or info["fps"],
        duration=meta.duration or info["duration"],
        file_size=path.stat().st_size,
    )
    db.add(vs)
    db.commit()
    db.refresh(vs)
    return vs
