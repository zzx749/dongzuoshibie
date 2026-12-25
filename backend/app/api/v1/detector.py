"""检测器状态接口：模型加载状态 / GPU / 推理设备。"""
from fastapi import APIRouter

from app.schemas.detector import DetectorStatusOut
from app.services.detector import DetectorError, person_detector

router = APIRouter(prefix="/api/detector", tags=["detector"])


@router.get("/status", response_model=DetectorStatusOut)
def detector_status():
    """模型与推理设备状态（未加载时触发一次懒加载）。"""
    if not person_detector.is_loaded:
        try:
            person_detector.ensure_loaded()
        except DetectorError:
            pass  # 状态对象会包含 load_error
    return person_detector.status()
