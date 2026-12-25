from datetime import datetime

from fastapi import APIRouter

from app.core.config import settings
from app.schemas.system import GpuInfo, HealthOut, SystemStatusOut

router = APIRouter(tags=["system"])


@router.get("/api/health", response_model=HealthOut)
def health():
    return HealthOut(
        status="ok",
        service=settings.app_name,
        version=settings.version,
        time=datetime.now().isoformat(),
    )


@router.get("/api/system/status", response_model=SystemStatusOut)
def system_status():
    """GPU / 存储 / 数据库 / 模型信息（GPU 使用 torch 真实探测）。"""
    gpu: dict = {"cuda_available": False, "device_count": 0, "error": None}
    try:
        import torch

        cuda = torch.cuda.is_available()
        gpu.update(
            {
                "cuda_available": cuda,
                "device_count": torch.cuda.device_count(),
                "device_name": torch.cuda.get_device_name(0) if cuda else None,
                "total_memory_gb": round(
                    torch.cuda.get_device_properties(0).total_memory / 1024 ** 3, 2
                )
                if cuda
                else None,
                "cuda_version": torch.version.cuda,
                "torch_version": torch.__version__,
            }
        )
    except Exception as exc:  # noqa: BLE001
        gpu["error"] = str(exc)

    return SystemStatusOut(
        gpu=GpuInfo(**gpu),
        storage={
            "video_dir": str(settings.video_dir),
            "result_dir": str(settings.result_dir),
            "model_dir": str(settings.model_dir),
        },
        database={"path": str(settings.db_path), "ok": True},
        model={"name": settings.model_name, "conf_threshold": settings.conf_threshold},
        device=settings.device,
    )
