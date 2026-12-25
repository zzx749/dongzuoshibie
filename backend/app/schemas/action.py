from pydantic import BaseModel


class ActionEventOut(BaseModel):
    id: int
    task_id: int
    care_order_id: int | None = None
    actor_track_id: int | None = None
    actor_person_id: int | None = None
    actor_role: str | None = None
    target_track_id: int | None = None
    target_person_id: int | None = None
    target_role: str | None = None
    action_class: str
    confidence: float
    start_frame: int
    end_frame: int
    start_time: float
    end_time: float
    trigger_state: str | None = None
    model_version: str | None = None
    dataset_version: str | None = None


class ActionListOut(BaseModel):
    total: int
    items: list[ActionEventOut] = []


class ActionClassStat(BaseModel):
    action_class: str
    count: int
    duration: float


class ActionSummaryOut(BaseModel):
    task_id: int
    total_events: int
    classes: list[ActionClassStat] = []
    message: str | None = None


class ActionConfigOut(BaseModel):
    available: bool
    prototype: bool = False
    classes: list[str]
    labels: dict[str, str]
    model_version: str | None = None
    dataset_version: str | None = None
    arch: str | None = None
    conf_threshold: float
    window_sec: float
    step_sec: float
    frames: int
    trigger_states: list[str]
    message: str | None = None
