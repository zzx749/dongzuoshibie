"""应用配置。

读取 backend/.env（不存在则使用默认值），所有运行期路径均可配置。
"""
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_DIR.parent

load_dotenv(BACKEND_DIR / ".env")


def _env(key: str, default: str) -> str:
    import os
    return os.getenv(key, default)


def _path_env(key: str, default: Path) -> Path:
    raw = _env(key, str(default))
    p = Path(raw)
    return p if p.is_absolute() else (PROJECT_ROOT / p)


class Settings:
    def __init__(self) -> None:
        self.app_name = "基于人体目标检测的照护动作识别系统 V1.0"
        self.version = "0.1.0"

        self.app_host = _env("APP_HOST", "127.0.0.1")
        self.app_port = int(_env("APP_PORT", "8000"))

        storage = PROJECT_ROOT / "storage"
        self.storage_dir = _path_env("STORAGE_DIR", storage)
        self.video_dir = _path_env("VIDEO_DIR", self.storage_dir / "videos")
        self.result_dir = _path_env("RESULT_DIR", self.storage_dir / "results")
        self.model_dir = _path_env("MODEL_DIR", self.storage_dir / "models")
        self.db_dir = _path_env("DB_DIR", self.storage_dir / "db")
        self.db_file = _env("DB_FILE", "app.db")
        self.db_path = self.db_dir / self.db_file

        self.cors_origins = [
            o.strip()
            for o in _env("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
            if o.strip()
        ]

        self.model_name = _env("MODEL_NAME", "yolov8n.pt")
        self.conf_threshold = float(_env("CONF_THRESHOLD", "0.25"))
        self.device = _env("DEVICE", "cuda")

        # 视频上传与摄像头
        self.allowed_video_exts = [
            e.strip().lower()
            for e in _env("ALLOWED_VIDEO_EXTS", ".mp4,.avi,.mov,.mkv,.webm").split(",")
            if e.strip()
        ]
        self.max_upload_mb = int(_env("MAX_UPLOAD_MB", "2048"))
        self.camera_probe_max = int(_env("CAMERA_PROBE_MAX", "8"))

        # 推理参数
        self.model_imgsz = int(_env("MODEL_IMGSZ", "640"))
        self.model_half = _env("MODEL_HALF", "true").lower() in ("1", "true", "yes")

        # ByteTrack 跟踪参数（集中配置，不在代码中散落硬编码）
        self.tracker_params = {
            "track_high_thresh": float(_env("TRACK_HIGH_THRESH", "0.25")),
            "track_low_thresh": float(_env("TRACK_LOW_THRESH", "0.1")),
            "new_track_thresh": float(_env("NEW_TRACK_THRESH", "0.25")),
            "track_buffer": int(_env("TRACK_BUFFER", "30")),
            "match_thresh": float(_env("MATCH_THRESH", "0.8")),
            "fuse_score": _env("FUSE_SCORE", "true").lower() in ("1", "true", "yes"),
        }

        # 交互状态判定参数（集中配置；距离均为按画面宽高归一化后的值）
        self.interaction_params = {
            "contact_dist_norm": float(_env("CONTACT_DIST_NORM", "0.15")),
            "contact_iou": float(_env("CONTACT_IOU", "0.05")),
            "approach_dist_norm": float(_env("APPROACH_DIST_NORM", "0.40")),
            "separated_dist_norm": float(_env("SEPARATED_DIST_NORM", "0.60")),
            # 滞回：退出阈值 = 进入阈值 × 系数（接触候选退出阈值 = contact_dist_norm × factor）
            "hysteresis_factor": float(_env("HYSTERESIS_FACTOR", "1.2")),
            "confirm_frames": int(_env("CONFIRM_FRAMES", "3")),
            "lost_tolerance_frames": int(_env("LOST_TOLERANCE_FRAMES", "15")),
            "trend_window": int(_env("TREND_WINDOW", "5")),
            "trend_eps": float(_env("TREND_EPS", "0.005")),
        }
        self.interaction_algorithm_version = _env("INTERACTION_ALGORITHM_VERSION", "v1.0")

        # 姿态提取参数（裁剪式 YOLOv8n-Pose）
        self.pose_model_name = _env("POSE_MODEL_NAME", "yolov8n-pose.pt")
        self.pose_crop_expand = float(_env("POSE_CROP_EXPAND", "0.25"))
        self.pose_min_box = int(_env("POSE_MIN_BOX", "32"))
        self.pose_conf_threshold = float(_env("POSE_CONF_THRESHOLD", "0.25"))
        self.pose_keypoint_conf_thresh = float(_env("POSE_KP_CONF", "0.3"))
        self.pose_match_iou = float(_env("POSE_MATCH_IOU", "0.25"))
        # 匹配增强：中心距离（相对目标框最大边）+ 歧义余量（IoU 差）
        self.pose_center_dist = float(_env("POSE_CENTER_DIST", "0.5"))
        self.pose_ambiguity_margin = float(_env("POSE_AMBIGUITY_MARGIN", "0.15"))

        # 低质帧处理参数
        self.frame_blur_thresh = float(_env("FRAME_BLUR_THRESH", "100"))
        self.frame_overexpose_bright = int(_env("FRAME_OVEREXPOSE_BRIGHT", "250"))
        self.frame_overexpose_ratio = float(_env("FRAME_OVEREXPOSE_RATIO", "0.35"))
        self.frame_occlusion_ratio = float(_env("FRAME_OCCLUSION_RATIO", "0.5"))
        self.frame_quality_version = _env("FRAME_QUALITY_VERSION", "v1.0")

        # 动作分类（7.3）参数
        self.action_window_sec = float(_env("ACTION_WINDOW_SEC", "2.0"))
        self.action_step_sec = float(_env("ACTION_STEP_SEC", "1.0"))
        self.action_frames = int(_env("ACTION_FRAMES", "30"))
        self.action_conf_threshold = float(_env("ACTION_CONF_THRESHOLD", "0.6"))
        self.action_trigger_states = [
            s.strip() for s in _env("ACTION_TRIGGER_STATES", "CONTACT,APPROACHING").split(",") if s.strip()
        ]

        # 跟踪器类型与外观特征匹配（BoT-SORT）
        self.tracker_type = _env("TRACKER_TYPE", "botsort").lower()  # botsort | bytetrack
        self.tracker_appearance = _env("TRACKER_APPEARANCE", "true").lower() in ("1", "true", "yes")
        self.tracker_proximity_thresh = float(_env("TRACKER_PROXIMITY_THRESH", "0.5"))
        self.tracker_appearance_thresh = float(_env("TRACKER_APPEARANCE_THRESH", "0.8"))

        # 动作模型目录（留空=storage/models 正式路径；可指定原型目录以启用原型演示，不改变 V1 正式状态）
        amd = _env("ACTION_MODEL_DIR", "").strip()
        if amd:
            p = Path(amd)
            self.action_model_dir: Path | None = p if p.is_absolute() else (PROJECT_ROOT / p)
        else:
            self.action_model_dir = None

    def ensure_dirs(self) -> None:
        """确保所有运行期目录存在。"""
        for d in (self.video_dir, self.result_dir, self.model_dir, self.db_dir):
            d.mkdir(parents=True, exist_ok=True)

    def model_path(self) -> Path:
        """模型权重路径；相对路径一律落到 model_dir 下。"""
        p = Path(self.model_name)
        return p if p.is_absolute() else (self.model_dir / p.name)

    def pose_model_path(self) -> Path:
        """姿态模型权重路径。"""
        p = Path(self.pose_model_name)
        return p if p.is_absolute() else (self.model_dir / p.name)

    def database_url(self) -> str:
        return f"sqlite:///{self.db_path.as_posix()}"


settings = Settings()
