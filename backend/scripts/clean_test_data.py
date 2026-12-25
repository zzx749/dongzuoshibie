"""测试数据隔离 / 清理脚本（默认仅列出；加 --apply 才实际删除）。

识别规则：人员编号/姓名含 TEST/CONS/WORKER 或姓名以“测试”开头；工单编号含 TEST/CONSIST/WORKER/V7；
    以及这些工单关联的任务及其派生的绑定/交互/姿态/质量/动作/检测记录。
不涉及视频文件（--apply 时一并删除 data 行，但视频文件由用户自行决定是否清理）。

用法（backend 目录）：
  ../.venv/Scripts/python.exe scripts/clean_test_data.py          # 仅列出（dry-run）
  ../.venv/Scripts/python.exe scripts/clean_test_data.py --apply  # 实际删除
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import or_  # noqa: E402

from app.db.session import SessionLocal  # noqa: E402
from app.models import (  # noqa: E402
    ActionEvent,
    AnalysisTask,
    CareOrder,
    CareOrderLog,
    Detection,
    DetectionFrame,
    FrameQuality,
    InteractionRecord,
    PersonProfile,
    PoseFrame,
    Track,
    TrackIdentityBinding,
)

PERSON_CODE_PATTERNS = ["%TEST%", "%CONS%", "%WORKER%"]
ORDER_CODE_PATTERNS = ["%TEST%", "%CONSIST%", "%WORKER%", "%V7%"]


def collect(db):
    persons = (
        db.query(PersonProfile)
        .filter(
            or_(
                *[PersonProfile.person_code.like(p) for p in PERSON_CODE_PATTERNS],
                PersonProfile.name.like("测试%"),
            )
        )
        .all()
    )
    person_ids = [p.id for p in persons]
    conds = [CareOrder.order_code.like(p) for p in ORDER_CODE_PATTERNS]
    if person_ids:
        conds += [CareOrder.caregiver_id.in_(person_ids), CareOrder.elder_id.in_(person_ids)]
    orders = db.query(CareOrder).filter(or_(*conds)).all()
    order_ids = [o.id for o in orders]
    task_ids = sorted({o.task_id for o in orders if o.task_id})
    return persons, orders, order_ids, task_ids


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="实际删除（默认仅列出）")
    args = ap.parse_args()
    db = SessionLocal()
    try:
        persons, orders, order_ids, task_ids = collect(db)
        print(f"测试人员: {[ (p.id, p.person_code, p.name) for p in persons ]}")
        print(f"测试工单: {[ (o.id, o.order_code) for o in orders ]}")
        print(f"关联任务: {task_ids}")
        counts = {}
        if task_ids:
            counts["bindings"] = db.query(TrackIdentityBinding).filter(TrackIdentityBinding.task_id.in_(task_ids)).count()
            counts["interaction_record"] = db.query(InteractionRecord).filter(InteractionRecord.task_id.in_(task_ids)).count()
            counts["pose_frame"] = db.query(PoseFrame).filter(PoseFrame.task_id.in_(task_ids)).count()
            counts["frame_quality"] = db.query(FrameQuality).filter(FrameQuality.task_id.in_(task_ids)).count()
            counts["action_event"] = db.query(ActionEvent).filter(ActionEvent.task_id.in_(task_ids)).count()
            counts["detection"] = db.query(Detection).filter(Detection.task_id.in_(task_ids)).count()
            counts["detection_frame"] = db.query(DetectionFrame).filter(DetectionFrame.task_id.in_(task_ids)).count()
            counts["track"] = db.query(Track).filter(Track.task_id.in_(task_ids)).count()
        counts["care_order_log"] = db.query(CareOrderLog).filter(CareOrderLog.order_id.in_(order_ids)).count() if order_ids else 0
        counts["care_order"] = len(orders)
        counts["person_profile"] = len(persons)
        counts["analysis_task"] = len(task_ids)
        print("待清理记录数:", counts)
        other_tasks = db.query(AnalysisTask).filter(~AnalysisTask.id.in_(task_ids)).order_by(AnalysisTask.id).all() if task_ids else db.query(AnalysisTask).all()
        print(f"未纳入本脚本的其他任务（保留）: {[t.id for t in other_tasks]}")
        if not args.apply:
            print("\n[dry-run] 未删除任何数据；加 --apply 才会执行删除。")
            return
        if task_ids:
            for model in (TrackIdentityBinding, InteractionRecord, PoseFrame, FrameQuality, ActionEvent, Detection, DetectionFrame, Track):
                db.query(model).filter(model.task_id.in_(task_ids)).delete(synchronize_session=False)
            db.query(AnalysisTask).filter(AnalysisTask.id.in_(task_ids)).delete(synchronize_session=False)
        if order_ids:
            db.query(CareOrderLog).filter(CareOrderLog.order_id.in_(order_ids)).delete(synchronize_session=False)
            db.query(CareOrder).filter(CareOrder.id.in_(order_ids)).delete(synchronize_session=False)
        # 已删除任务仍被人员绑定引用？上面已按 task_ids 删除绑定
        if persons:
            remaining_bind = db.query(TrackIdentityBinding).filter(TrackIdentityBinding.person_id.in_([p.id for p in persons])).count()
            remaining_order = db.query(CareOrder).filter(or_(CareOrder.caregiver_id.in_([p.id for p in persons]), CareOrder.elder_id.in_([p.id for p in persons]))).count()
            if remaining_bind or remaining_order:
                print(f"[警告] 仍有记录引用测试人员（bindings={remaining_bind}, orders={remaining_order}），未删除人员档案。")
            else:
                db.query(PersonProfile).filter(PersonProfile.id.in_([p.id for p in persons])).delete(synchronize_session=False)
        db.commit()
        print("已清理。")
    finally:
        db.close()


if __name__ == "__main__":
    main()
