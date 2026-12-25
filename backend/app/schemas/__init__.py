from app.schemas.video_source import VideoSourceCreate, VideoSourceOut
from app.schemas.analysis_task import AnalysisTaskOut, TaskDetectIn
from app.schemas.detection import DetectionOut, DetectionFrameOut
from app.schemas.detector import DetectorStatusOut
from app.schemas.track import FrameTrackOut, TrackStatsOut, TrajectoryPointOut
from app.schemas.person import PersonCreate, PersonOut, PersonUpdate
from app.schemas.care_order import (
    CareOrderCreate,
    CareOrderLogOut,
    CareOrderOut,
    CareOrderUpdate,
    LinkVideoIn,
)
from app.schemas.binding import BindingCreate, BindingOut, BindingUpdate
from app.schemas.identity import IdentityStatusOut
from app.schemas.interaction import (
    InteractionConfigOut,
    InteractionListOut,
    InteractionOut,
    InteractionSummaryOut,
    StateStatOut,
)
from app.schemas.pose import (
    PoseAnalyzeOut,
    PoseConfigOut,
    PoseFramePairOut,
    PoseListOut,
    PoseOut,
)
from app.schemas.quality import (
    QualityConfigOut,
    QualityListOut,
    QualityOut,
    QualitySummaryOut,
)
from app.schemas.action import (
    ActionClassStat,
    ActionConfigOut,
    ActionEventOut,
    ActionListOut,
    ActionSummaryOut,
)
from app.schemas.system import HealthOut, SystemStatusOut, GpuInfo

__all__ = [
    "VideoSourceCreate",
    "VideoSourceOut",
    "AnalysisTaskOut",
    "TaskDetectIn",
    "DetectionOut",
    "DetectionFrameOut",
    "DetectorStatusOut",
    "FrameTrackOut",
    "TrackStatsOut",
    "TrajectoryPointOut",
    "PersonCreate",
    "PersonOut",
    "PersonUpdate",
    "CareOrderCreate",
    "CareOrderOut",
    "CareOrderUpdate",
    "CareOrderLogOut",
    "LinkVideoIn",
    "BindingCreate",
    "BindingOut",
    "BindingUpdate",
    "IdentityStatusOut",
    "InteractionConfigOut",
    "InteractionListOut",
    "InteractionOut",
    "InteractionSummaryOut",
    "StateStatOut",
    "PoseAnalyzeOut",
    "PoseConfigOut",
    "PoseFramePairOut",
    "PoseListOut",
    "PoseOut",
    "QualityConfigOut",
    "QualityListOut",
    "QualityOut",
    "QualitySummaryOut",
    "ActionClassStat",
    "ActionConfigOut",
    "ActionEventOut",
    "ActionListOut",
    "ActionSummaryOut",
    "HealthOut",
    "SystemStatusOut",
    "GpuInfo",
]
