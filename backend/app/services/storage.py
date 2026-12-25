"""存储路径与文件名管理：上传文件以 uuid 落盘，规避中文/特殊文件名问题。"""
import uuid
from pathlib import Path

from app.core.config import settings


def recover_display_name(filename: str) -> str:
    """还原被 latin-1 误解码的中文文件名。

    multipart 头中的文件名按 latin-1 解码，中文（UTF-8 或 GBK 字节）会变乱码。
    这里按字节还原，再依次尝试 UTF-8 / GBK 解码；无法还原时原样返回。
    """
    if not filename:
        return filename
    try:
        raw = filename.encode("latin-1")
    except UnicodeEncodeError:
        return filename  # 已含非 latin-1 字符，视为正常文本
    for enc in ("utf-8", "gbk", "gb2312"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return filename


def extension_of(filename: str) -> str:
    return Path(filename).suffix.lower()


def is_allowed(filename: str) -> bool:
    return extension_of(filename) in set(settings.allowed_video_exts)


def build_stored_path(filename: str) -> Path:
    """生成 storage/videos 下的唯一文件名（uuid + 原扩展名）。"""
    ext = extension_of(filename)
    if ext not in settings.allowed_video_exts:
        ext = ".mp4"
    return settings.video_dir / f"{uuid.uuid4().hex}{ext}"
