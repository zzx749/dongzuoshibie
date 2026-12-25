from pydantic import BaseModel


class DetectorStatusOut(BaseModel):
    model_path: str
    model_exists: bool
    loaded: bool
    device: str | None = None
    gpu_name: str | None = None
    cuda_available: bool
    half: bool
    conf_threshold: float
    imgsz: int
    load_error: str | None = None
