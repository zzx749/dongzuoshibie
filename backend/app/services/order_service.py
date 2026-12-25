"""照护工单状态机：根据视频/分析任务/身份绑定情况自动推导工单状态。"""
from app.models import AnalysisTask, CareOrder, TrackIdentityBinding


def compute_order_status(order: CareOrder, db) -> str:
    """推导工单当前状态（仅依据当前有效绑定，忽略 RELEASED 历史）。

    COMPLETED 要求：护工、老人两个角色均有有效绑定，且绑定人分别等于
    工单指定的 caregiver_id / elder_id（身份一致性）。
    """
    if order.status == "CANCELLED":
        return "CANCELLED"
    if order.task_id:
        task = db.get(AnalysisTask, order.task_id)
        if task is not None and task.status == "success":
            active = (
                db.query(TrackIdentityBinding)
                .filter(
                    TrackIdentityBinding.task_id == order.task_id,
                    TrackIdentityBinding.binding_status == "ACTIVE",
                )
                .all()
            )
            cg = next((b for b in active if b.role == "CAREGIVER"), None)
            el = next((b for b in active if b.role == "ELDER"), None)
            if (
                cg is not None
                and el is not None
                and cg.person_id == order.caregiver_id
                and el.person_id == order.elder_id
            ):
                return "COMPLETED"
            # 有任意有效绑定但未满足一致性 → 待身份绑定
            return "BINDING_PENDING"
        # 任务运行中 / 失败 / 停止
        return "ANALYZING"
    if order.video_id:
        return "VIDEO_LINKED"
    return "CREATED"


def refresh_order_status(order_id: int, db) -> None:
    """按当前状态重算并持久化工单状态（仅在实际变化时更新）。"""
    order = db.get(CareOrder, order_id)
    if order is None:
        return
    new_status = compute_order_status(order, db)
    if order.status != new_status:
        order.status = new_status
        db.add(order)
