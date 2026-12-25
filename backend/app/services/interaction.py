"""护工与老人交互状态判定核心服务。

- 纯几何：中心距离 / 归一化中心距离 / 边框距离 / IoU / 相对方位
- 状态机：SEPARATED / APPROACHING / CONTACT（接触候选）/ UNKNOWN
- 平滑与防抖：连续帧确认 + 滞回阈值 + 距离趋势 + 短暂丢失容忍
- raw_state（原始几何判定）与 state（平滑后）分开输出，便于调试
- 每个任务独立实例，状态历史不跨任务共享
"""
from dataclasses import dataclass
from collections import deque

from app.constants import (
    QUALITY_INVALID,
    QUALITY_OBSERVED,
    QUALITY_PREDICTED,
    QUALITY_UNOBSERVED,
    REASON_BINDING_INCOMPLETE,
    REASON_BOTH_MISSING,
    REASON_CAREGIVER_MISSING,
    REASON_ELDER_MISSING,
    REASON_IDENTITY_INCONSISTENT,
    REASON_INVALID_BBOX,
    REASON_LOST_TIMEOUT,
    REASON_NO_CARE_ORDER,
    STATE_APPROACHING,
    STATE_CONTACT,
    STATE_SEPARATED,
    STATE_UNKNOWN,
    TREND_APPROACHING,
    TREND_SEPARATING,
    TREND_STABLE,
)
from app.services import interaction_geometry as geo


@dataclass
class InteractionOutcome:
    frame_index: int
    timestamp: float
    state: str
    raw_state: str | None
    distance_center: float | None = None
    distance_normalized: float | None = None
    distance_bbox: float | None = None
    iou: float | None = None
    relative_direction: str | None = None
    confidence: float = 0.0
    is_observed: bool = False
    quality_status: str = QUALITY_UNOBSERVED
    reason: str | None = None
    caregiver_track_id: int | None = None
    elder_track_id: int | None = None
    caregiver_person_id: int | None = None
    elder_person_id: int | None = None


class InteractionAnalyzer:
    """独立交互分析器（每任务/每次重算创建实例，状态不共享）。"""

    def __init__(
        self,
        params: dict | None = None,
        algorithm_version: str = "v1.0",
        caregiver_track_id: int | None = None,
        elder_track_id: int | None = None,
        caregiver_person_id: int | None = None,
        elder_person_id: int | None = None,
        bind_state: str = "ok",
        bind_reason: str | None = None,
    ) -> None:
        from app.core.config import settings

        cfg = dict(settings.interaction_params)
        if params:
            cfg.update(params)
        self.cfg = cfg
        self.version = algorithm_version
        self.caregiver_track_id = caregiver_track_id
        self.elder_track_id = elder_track_id
        self.caregiver_person_id = caregiver_person_id
        self.elder_person_id = elder_person_id
        self._bind_state = bind_state
        self._bind_reason = bind_reason
        self._state: str = STATE_UNKNOWN
        self._raw_counter = 0
        self._lost_counter = 0
        self._recent_dists: deque = deque(maxlen=self.cfg["trend_window"] + 1)

    # ------------------------------------------------------------------
    @property
    def valid(self) -> bool:
        """身份上下文有效（可执行真实判定）。"""
        return self._bind_state == "ok"

    def reset(self) -> None:
        self._state = STATE_UNKNOWN
        self._raw_counter = 0
        self._lost_counter = 0
        self._recent_dists.clear()

    # ------------------------------------------------------------------
    def update(
        self,
        frame_index: int,
        timestamp: float,
        cg_obs: dict | None,
        el_obs: dict | None,
        width: int,
        height: int,
    ) -> InteractionOutcome:
        """逐帧更新。cg_obs/el_obs 为 {"bbox": (x1,y1,x2,y2), "conf": float} 或 None。"""
        if not self.valid:
            return self._unbound_outcome(frame_index, timestamp)

        cg_present = cg_obs is not None
        el_present = el_obs is not None
        if cg_present and not geo.is_valid_bbox(cg_obs["bbox"], width, height):
            return self._missing(frame_index, timestamp, REASON_INVALID_BBOX, "护工目标框无效")
        if el_present and not geo.is_valid_bbox(el_obs["bbox"], width, height):
            return self._missing(frame_index, timestamp, REASON_INVALID_BBOX, "老人目标框无效")

        if cg_present and el_present:
            self._lost_counter = 0
            metrics = geo.compute_pair_metrics(cg_obs["bbox"], el_obs["bbox"], width, height)
            self._recent_dists.append(metrics["distance_normalized"])
            raw = self._raw_state(metrics)
            trend = self._trend()
            state = self._smooth(raw, metrics, trend)
            conf = round(min(cg_obs["conf"], el_obs["conf"]), 3)
            return InteractionOutcome(
                frame_index=frame_index,
                timestamp=timestamp,
                state=state,
                raw_state=raw,
                distance_center=metrics["distance_center"],
                distance_normalized=metrics["distance_normalized"],
                distance_bbox=metrics["distance_bbox"],
                iou=metrics["iou"],
                relative_direction=metrics["relative_direction"],
                confidence=conf,
                is_observed=True,
                quality_status=QUALITY_OBSERVED,
                reason=None,
                caregiver_track_id=self.caregiver_track_id,
                elder_track_id=self.elder_track_id,
                caregiver_person_id=self.caregiver_person_id,
                elder_person_id=self.elder_person_id,
            )

        # 一方或双方缺失
        if not cg_present and not el_present:
            reason = REASON_BOTH_MISSING
        elif not cg_present:
            reason = REASON_CAREGIVER_MISSING
        else:
            reason = REASON_ELDER_MISSING
        return self._missing(frame_index, timestamp, reason)

    # ------------------------------------------------------------------
    def _raw_state(self, m: dict) -> str:
        """原始几何判定（无平滑）。"""
        if (
            m["iou"] >= self.cfg["contact_iou"]
            or m["distance_bbox"] == 0
            or m["distance_normalized"] < self.cfg["contact_dist_norm"]
        ):
            return STATE_CONTACT
        if m["distance_normalized"] < self.cfg["approach_dist_norm"]:
            return STATE_APPROACHING
        return STATE_SEPARATED

    def _trend(self) -> str:
        """归一化距离趋势：最近窗口内首尾比较（负=距离减小=接近）。"""
        d = list(self._recent_dists)
        if len(d) < 2:
            return TREND_STABLE
        diff = d[-1] - d[0]
        eps = self.cfg["trend_eps"]
        if diff < -eps:
            return TREND_APPROACHING
        if diff > eps:
            return TREND_SEPARATING
        return TREND_STABLE

    def _smooth(self, raw: str, m: dict, trend: str) -> str:
        """滞回 + 连续帧确认 + 趋势平滑。"""
        st = self._state
        cf = self.cfg["confirm_frames"]
        norm = m["distance_normalized"]
        contact_exit = self.cfg["contact_dist_norm"] * self.cfg["hysteresis_factor"]
        separated_dist = self.cfg["separated_dist_norm"]

        new_state = st
        if st == STATE_SEPARATED:
            if raw in (STATE_APPROACHING, STATE_CONTACT) and trend != TREND_SEPARATING:
                self._raw_counter += 1
                if self._raw_counter >= cf:
                    new_state = raw
            else:
                self._raw_counter = 0
        elif st == STATE_APPROACHING:
            if raw == STATE_CONTACT:
                self._raw_counter += 1
                if self._raw_counter >= cf:
                    new_state = STATE_CONTACT
            elif raw == STATE_SEPARATED and norm > separated_dist and trend != TREND_APPROACHING:
                self._raw_counter += 1
                if self._raw_counter >= cf:
                    new_state = STATE_SEPARATED
            else:
                self._raw_counter = 0
        elif st == STATE_CONTACT:
            if norm > contact_exit and norm <= separated_dist:
                # 接触退出（滞回阈值）→ 回到接近
                self._raw_counter += 1
                if self._raw_counter >= cf:
                    new_state = STATE_APPROACHING
            elif norm > separated_dist and trend != TREND_APPROACHING:
                self._raw_counter += 1
                if self._raw_counter >= cf:
                    new_state = STATE_SEPARATED
            else:
                self._raw_counter = 0
        else:  # UNKNOWN
            if raw in (STATE_APPROACHING, STATE_CONTACT, STATE_SEPARATED):
                self._raw_counter += 1
                if self._raw_counter >= cf:
                    new_state = raw
            else:
                self._raw_counter = 0

        if new_state != st:
            self._raw_counter = 0
        self._state = new_state
        return new_state

    def _missing(self, frame_index, timestamp, reason: str, note: str | None = None) -> InteractionOutcome:
        """一方/双方缺失：容忍期内保留预测状态，超时转 UNKNOWN。"""
        self._lost_counter += 1
        keep = self._state != STATE_UNKNOWN and self._lost_counter <= self.cfg["lost_tolerance_frames"]
        if keep:
            state = self._state
            quality = QUALITY_PREDICTED
        else:
            state = STATE_UNKNOWN
            quality = QUALITY_UNOBSERVED
            if self._state != STATE_UNKNOWN:
                reason = REASON_LOST_TIMEOUT  # 曾有效但丢失超时
        self._state = state
        return InteractionOutcome(
            frame_index=frame_index,
            timestamp=timestamp,
            state=state,
            raw_state=None,
            confidence=0.0,
            is_observed=False,
            quality_status=quality,
            reason=reason,
            caregiver_track_id=self.caregiver_track_id,
            elder_track_id=self.elder_track_id,
            caregiver_person_id=self.caregiver_person_id,
            elder_person_id=self.elder_person_id,
        )

    def _unbound_outcome(self, frame_index, timestamp) -> InteractionOutcome:
        """身份上下文无效（无工单 / 绑定不完整 / 不一致）。"""
        reason = self._bind_reason or REASON_NO_CARE_ORDER
        return InteractionOutcome(
            frame_index=frame_index,
            timestamp=timestamp,
            state=STATE_UNKNOWN,
            raw_state=None,
            confidence=0.0,
            is_observed=False,
            quality_status=QUALITY_INVALID,
            reason=reason,
        )


def build_unbound_analyzer(bind_reason: str, params: dict | None = None) -> InteractionAnalyzer:
    """构造一个仅输出 UNKNOWN 原因的分析器（用于无工单/绑定不完整的任务）。"""
    return InteractionAnalyzer(bind_state="invalid", bind_reason=bind_reason, params=params)


def extract_bound_observations(
    per_frame: dict | None,
    caregiver_track_id: int | None,
    elder_track_id: int | None,
) -> tuple[dict | None, dict | None]:
    """从一帧的 track→观测 映射中只提取指定护工/老人的观测。

    其他人员的 track 一律不参与交互判定；指定人员缺失返回 None，绝不用他人 track 替代。
    """
    fm = per_frame or {}
    cg = fm.get(caregiver_track_id) if caregiver_track_id is not None else None
    el = fm.get(elder_track_id) if elder_track_id is not None else None
    return cg, el
