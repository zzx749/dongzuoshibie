"""视频源接口：上传 / 列表 / 详情 / 删除 / 预览。"""
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.models import AnalysisTask, VideoSource
from app.schemas.video_source import VideoSourceOut
from app.services import storage
from app.services.video_source import VideoSourceError, probe_video

router = APIRouter(prefix="/api/videos", tags=["videos"])

MEDIA_TYPES = {
    ".mp4": "video/mp4",
    ".avi": "video/x-msvideo",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
}

_MAX_BYTES_LIMIT = 1024 * 1024  # 每次流式读块大小


@router.get("", response_model=list[VideoSourceOut])
def list_videos(db: Session = Depends(get_db)):
    """视频列表（按创建时间倒序）。"""
    return db.query(VideoSource).order_by(VideoSource.id.desc()).all()


@router.post("/upload", response_model=VideoSourceOut)
async def upload_video(
    file: UploadFile = File(...),
    name: str | None = Form(None),
    db: Session = Depends(get_db),
):
    """流式上传视频：逐块写盘（不整段进内存），校验格式与内容，解析元数据入库。"""
    filename = storage.recover_display_name(file.filename or "video.mp4")
    if not storage.is_allowed(filename):
        raise HTTPException(
            400,
            f"不支持的视频格式，允许: {', '.join(settings.allowed_video_exts)}",
        )

    settings.video_dir.mkdir(parents=True, exist_ok=True)
    dest = storage.build_stored_path(filename)
    size = 0
    try:
        with dest.open("wb") as out:
            while chunk := await file.read(_MAX_BYTES_LIMIT):
                size += len(chunk)
                if size > settings.max_upload_mb * 1024 * 1024:
                    raise HTTPException(
                        400,
                        f"文件超过大小限制 {settings.max_upload_mb}MB",
                    )
                out.write(chunk)
    except HTTPException:
        dest.unlink(missing_ok=True)
        raise
    except Exception as exc:  # noqa: BLE001
        dest.unlink(missing_ok=True)
        raise HTTPException(500, f"保存文件失败: {exc}") from exc

    # 解码校验 + 元数据解析
    try:
        meta = probe_video(str(dest))
    except VideoSourceError as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, f"视频文件损坏或无法解码: {exc}") from exc

    display_name = storage.recover_display_name(name) if name else None
    vs = VideoSource(
        name=display_name or Path(filename).stem,
        source_type="file",
        path=str(dest),
        width=meta.width,
        height=meta.height,
        fps=meta.fps,
        duration=meta.duration,
        file_size=size,
    )
    db.add(vs)
    db.commit()
    db.refresh(vs)
    return vs


@router.get("/{video_id}", response_model=VideoSourceOut)
def get_video(video_id: int, db: Session = Depends(get_db)):
    vs = db.get(VideoSource, video_id)
    if vs is None:
        raise HTTPException(404, "视频不存在")
    return vs


@router.get("/{video_id}/preview")
def preview_video(video_id: int, db: Session = Depends(get_db)):
    """视频播放预览：以原生文件流返回（支持 Range 拖动/暂停），不加载进内存。"""
    vs = db.get(VideoSource, video_id)
    if vs is None:
        raise HTTPException(404, "视频不存在")
    path = Path(vs.path)
    if not path.exists():
        raise HTTPException(404, "视频文件不存在")
    media_type = MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(str(path), media_type=media_type)


@router.delete("/{video_id}")
def delete_video(video_id: int, db: Session = Depends(get_db)):
    """删除视频：存在运行中的分析任务时拒绝删除。"""
    vs = db.get(VideoSource, video_id)
    if vs is None:
        raise HTTPException(404, "视频不存在")

    running = (
        db.query(AnalysisTask)
        .filter(
            AnalysisTask.video_source_id == video_id,
            AnalysisTask.status.in_(["pending", "running", "paused"]),
        )
        .count()
    )
    if running > 0:
        raise HTTPException(409, "该视频存在运行中的分析任务，不能删除")

    path = Path(vs.path)
    if path.exists():
        path.unlink()
    db.delete(vs)
    db.commit()
    return {"ok": True, "deleted_id": video_id}
