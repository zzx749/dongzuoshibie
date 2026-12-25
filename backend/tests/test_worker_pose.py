"""7.1 专项验收：worker 内联姿态链路验证。

新建测试任务，在 worker 启动前准备工单与身份绑定（绑定直接写入 DB，因为正常绑定接口
要求任务已有检测记录），然后直接调用真实 worker `run_video_detection_task`。
全程不调用 POST /pose/analyze（重提取接口），以验证姿态记录确由 worker 生成。

用法（后端已启动，backend 目录）：../.venv/Scripts/python.exe tests/test_worker_pose.py
"""
import json
import sys
import threading
import urllib.error
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.session import SessionLocal  # noqa: E402
from app.models import (  # noqa: E402
    AnalysisTask,
    CareOrder,
    Detection,
    InteractionRecord,
    PoseFrame,
    TrackIdentityBinding,
)
from app.workers.video_task import run_video_detection_task  # noqa: E402

BASE = "http://127.0.0.1:8000"
VIDEO_SRC = Path(__file__).resolve().parents[2] / "storage" / "tmp" / "sintel.mp4"
PASS = 0


def req(m, p, d=None):
    body = json.dumps(d).encode() if d is not None else None
    r = urllib.request.Request(BASE + p, data=body, headers={"Content-Type": "application/json"}, method=m)
    try:
        with urllib.request.urlopen(r) as x:
            return x.status, json.loads(x.read().decode() or "null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "null")


def check(name, ok, info=""):
    global PASS
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" | {info}" if info else ""))
    if not ok:
        raise SystemExit(f"测试失败于: {name}")
    PASS += 1


def upload_video(path: Path) -> dict:
    boundary = uuid.uuid4().hex
    part = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{path.name}"\r\n'
        f"Content-Type: video/mp4\r\n\r\n"
    ).encode("utf-8") + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode("utf-8")
    r = urllib.request.Request(BASE + "/api/videos/upload", data=part,
                               headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}, method="POST")
    with urllib.request.urlopen(r) as x:
        return json.loads(x.read().decode())


def main():
    print("=== 准备：新视频 + 工单（worker 启动前） ===")
    video = upload_video(VIDEO_SRC)
    video_id = video["id"]
    _, order = req("POST", "/api/care-orders", {
        "order_code": "ORDER-WORKER-POSE-001", "caregiver_id": 1, "elder_id": 2,
        "service_description": "worker内联姿态验证",
    })
    order_id = order["id"]
    req("POST", f"/api/care-orders/{order_id}/link-video", {"video_id": video_id})

    # 直接建任务（不启动 worker），随后写入绑定，再调用真实 worker
    s = SessionLocal()
    task = AnalysisTask(video_source_id=video_id, status="pending", progress=0.0)
    s.add(task)
    s.commit()
    s.refresh(task)
    task_id = task.id
    o = s.get(CareOrder, order_id)
    o.task_id = task_id
    # 绑定：sintel 确定性 track 3→护工张伟(1)，track 11→老人李明(2)
    s.add(TrackIdentityBinding(task_id=task_id, track_id=3, person_id=1, role="CAREGIVER", binding_status="ACTIVE"))
    s.add(TrackIdentityBinding(task_id=task_id, track_id=11, person_id=2, role="ELDER", binding_status="ACTIVE"))
    s.commit()
    s.close()
    print(f"新任务 task_id={task_id}（工单 {order_id}，绑定 track3/track11 已在 worker 启动前写入）")

    # 确认 worker 启动前无姿态记录
    s = SessionLocal()
    pre_pose = s.query(PoseFrame).filter(PoseFrame.task_id == task_id).count()
    s.close()
    check("worker 启动前无姿态记录", pre_pose == 0)

    # 启动真实 worker（阻塞直到结束）
    print("=== 运行真实 worker（run_video_detection_task） ===")
    stop = threading.Event()
    pause = threading.Event()
    t = threading.Thread(target=run_video_detection_task, args=(task_id, stop, pause))
    t.start()
    t.join(timeout=180)
    check("worker 运行结束", not t.is_alive())

    s = SessionLocal()
    task = s.get(AnalysisTask, task_id)
    check("任务状态 success", task.status == "success", f"status={task.status}")
    pose_rows = s.query(PoseFrame).filter(PoseFrame.task_id == task_id).all()
    cg = [r for r in pose_rows if r.role == "CAREGIVER"]
    el = [r for r in pose_rows if r.role == "ELDER"]
    check("worker 生成了姿态记录", len(pose_rows) > 0, f"total={len(pose_rows)}")
    check("每帧护工/老人各一条（1253×2）", len(cg) == 1253 and len(el) == 1253, f"cg={len(cg)} el={len(el)}")
    check("护工 track_id=3 全部记录", all(r.track_id == 3 for r in cg))
    check("老人 track_id=11 全部记录", all(r.track_id == 11 for r in el))
    from collections import Counter
    qc = Counter(r.quality_status for r in cg)
    qe = Counter(r.quality_status for r in el)
    print(f"  护工质量分布: {dict(qc)} | 老人质量分布: {dict(qe)}")
    obs_cg = [r for r in cg if r.quality_status == "observed"]
    check("护工有 observed 姿态(关键点17×3+valid_mask)", len(obs_cg) > 0 and len(obs_cg[0].keypoints) == 17 and len(obs_cg[0].keypoint_valid_mask) == 17)
    missing = [r for r in cg if r.quality_status == "missing"]
    check("缺失帧保存 missing + reason", len(missing) > 0 and all(r.reason for r in missing), f"missing={len(missing)} reason例={missing[0].reason if missing else None}")
    both41 = [r for r in pose_rows if r.frame_index == 41]
    check("帧41 护工/老人均 by worker observed",
          len(both41) == 2 and all(r.quality_status == "observed" for r in both41),
          str([(r.role, r.quality_status) for r in both41]))
    det3 = s.query(Detection).filter(Detection.task_id == task_id, Detection.track_id == 3).count()
    det11 = s.query(Detection).filter(Detection.task_id == task_id, Detection.track_id == 11).count()
    print(f"  worker 检测记录: track3={det3} 帧, track11={det11} 帧")
    inter_n = s.query(InteractionRecord).filter(InteractionRecord.task_id == task_id).count()
    print(f"  worker 交互记录: {inter_n} 条")
    s.close()

    # 与 GET pose API 对比
    _, api_res = req("GET", f"/api/tasks/{task_id}/pose?page_size=1")
    check("GET /pose API total 与 worker 记录一致", api_res["total"] == len(pose_rows), f"api={api_res['total']} db={len(pose_rows)}")
    _, pair41 = req("GET", f"/api/tasks/{task_id}/frames/41/pose")
    check("GET 帧41 API 返回双人 observed", pair41["caregiver"]["quality_status"] == "observed" and pair41["elder"]["quality_status"] == "observed")

    print(f"\n全部通过：{PASS} 项断言 | 测试任务 task_id={task_id}")


if __name__ == "__main__":
    main()
