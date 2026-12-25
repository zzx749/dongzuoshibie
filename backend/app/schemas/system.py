from pydantic import BaseModel


class HealthOut(BaseModel):
    status: str
    service: str
    version: str
    time: str


class GpuInfo(BaseModel):
    cuda_available: bool
    device_count: int
    device_name: str | None = None
    total_memory_gb: float | None = None
    cuda_version: str | None = None
    torch_version: str | None = None
    error: str | None = None


class SystemStatusOut(BaseModel):
    gpu: GpuInfo
    storage: dict[str, str]
    database: dict[str, str | bool]
    model: dict[str, str | float]
    device: str
