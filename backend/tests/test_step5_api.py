"""第五步集成测试（人员档案 / 工单 / 身份绑定 / 业务一致性）。

用法（后端已启动，端口 8000）：
    ../.venv/Scripts/python.exe test_step5_api.py
"""
import json
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

BASE = "http://127.0.0.1:8000"

# 测试用真实视频：项目根目录 storage/tmp/sintel.mp4（含人，处理快）
VIDEO_SRC = Path(__file__).resolve().parents[2] / "storage" / "tmp" / "sintel.mp4"


def upload_video(path: Path) -> dict:
    boundary = uuid.uuid4().hex
    data = path.read_bytes()
    part = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{path.name}"\r\n'
        f"Content-Type: video/mp4\r\n\r\n"
    ).encode("utf-8") + data + f"\r\n--{boundary}--\r\n".encode("utf-8")
    req = urllib.request.Request(
        BASE + "/api/videos/upload",
        data=part,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read().decode("utf-8"))


def _req(method: str, path: str, data: dict | None = None):
    body = json.dumps(data).encode("utf-8") if data is not None else None
    req = urllib.request.Request(
        BASE + path,
        data=body,
        headers={"Content-Type": "application/json"},
        method=method,
    )
    try:
        with urllib.request.urlopen(req) as r:
            raw = r.read().decode("utf-8")
            return r.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "ignore")
        try:
            detail = json.loads(raw).get("detail", raw)
        except json.JSONDecodeError:
            detail = raw
        return e.code, detail


def post(path, data): return _req("POST", path, data)
def get(path): return _req("GET", path)
def put(path, data): return _req("PUT", path, data)
def delete(path): return _req("DELETE", path)


def main():
    passed = 0

    def check(name: str, ok: bool, info: str = ""):
        nonlocal passed
        status = "PASS" if ok else "FAIL"
        print(f"[{status}] {name}" + (f" | {info}" if info else ""))
        if ok:
            passed += 1
        else:
            raise SystemExit(f"测试失败于: {name}")

    def create_person(code, name, ptype):
        code_, d = post("/api/persons", {"person_code": code, "name": name, "person_type": ptype})
        assert code_ == 200, f"创建人员失败: {code_} {d}"
        return d["id"]

    print("=== 测试A: 人员档案（基础） ===")
    zhang = create_person("CG-CONS-001", "测试-护工-张伟", "CAREGIVER")
    li = create_person("EL-CONS-001", "测试-老人-李明", "ELDER")
    liu = create_person("CG-CONS-002", "测试-护工-刘强", "CAREGIVER")
    zhao = create_person("EL-CONS-002", "测试-老人-赵敏", "ELDER")
    code, _ = post("/api/persons", {"person_code": "CG-CONS-001", "name": "x", "person_type": "CAREGIVER"})
    check("人员编号唯一", code == 400, f"code={code}")

    print("=== 测试B: 照护工单 + 关联任务 ===")
    # 上传一份真实含人视频（独立副本，避免与既有工单的视频占用冲突）
    assert VIDEO_SRC.exists(), f"测试视频不存在: {VIDEO_SRC}"
    video = upload_video(VIDEO_SRC)
    check("上传测试视频", "id" in video, f"video_id={video.get('id')}")
    video_id = video["id"]

    code, order = post("/api/care-orders", {
        "order_code": "ORDER-CONSIST-001", "caregiver_id": zhang, "elder_id": li,
        "service_description": "一致性校验测试",
    })
    check("创建工单", code == 200, f"code={code}")
    order_id = order["id"]
    code, linked = post(f"/api/care-orders/{order_id}/link-video", {"video_id": video_id})
    check("关联视频", code == 200 and linked["status"] == "VIDEO_LINKED")
    code, task = post("/api/tasks/detect", {"video_source_id": video_id, "care_order_id": order_id})
    check("创建关联工单的任务", code == 200, f"code={code}")
    task_id = task["id"]
    for _ in range(40):
        _, t = get(f"/api/tasks/{task_id}")
        if t["status"] in ("success", "failed", "stopped"):
            break
        time.sleep(1)
    check("任务完成", t["status"] == "success", f"status={t['status']}")
    _, tracks = get(f"/api/tasks/{task_id}/tracks")
    check("任务有跟踪数据", len(tracks) >= 3, f"tracks={len(tracks)}")
    ta, tb, tc = tracks[0]["track_id"], tracks[1]["track_id"], tracks[2]["track_id"]

    print("=== 一致性测试 1: 正常绑定（工单指定人员） ===")
    code, b_cg = post(f"/api/tasks/{task_id}/bindings", {
        "track_id": ta, "person_id": zhang, "role": "CAREGIVER", "bound_by": "test",
    })
    check("护工绑工单指定护工(张伟)", code == 200, f"code={code}")
    code, b_el = post(f"/api/tasks/{task_id}/bindings", {
        "track_id": tb, "person_id": li, "role": "ELDER",
    })
    check("老人绑工单指定老人(李明)", code == 200, f"code={code}")
    _, ist = get(f"/api/care-orders/{order_id}/identity-status")
    check("identity-status 一致", ist["consistent"] is True and ist["caregiver"]["track_id"] == ta and ist["elder"]["track_id"] == tb)
    _, o = get(f"/api/care-orders/{order_id}")
    check("工单状态=COMPLETED", o["status"] == "COMPLETED", f"status={o['status']}")

    print("=== 一致性测试 2-3: 绑定非工单指定人员被拒 ===")
    code, d2 = post(f"/api/tasks/{task_id}/bindings", {"track_id": tc, "person_id": liu, "role": "CAREGIVER"})
    check("护工绑定刘强被拒", code == 400 and "指定" in str(d2), f"code={code} detail={d2}")
    code, d3 = post(f"/api/tasks/{task_id}/bindings", {"track_id": tc, "person_id": zhao, "role": "ELDER"})
    check("老人绑定赵敏被拒", code == 400 and "指定" in str(d3), f"code={code} detail={d3}")

    print("=== 一致性测试 4: 解除护工后身份状态不再是完成 ===")
    code, rel = post(f"/api/tasks/{task_id}/bindings/{b_cg['id']}/release", None)
    check("解除护工绑定", code == 200 and rel["binding_status"] == "RELEASED")
    _, ist2 = get(f"/api/care-orders/{order_id}/identity-status")
    _, o2 = get(f"/api/care-orders/{order_id}")
    check("解绑后工单非COMPLETED", ist2["caregiver"] is None and o2["status"] != "COMPLETED", f"status={o2['status']}")

    print("=== 一致性测试 5: 解绑后绑定其他护工仍被拒 ===")
    code, d5 = post(f"/api/tasks/{task_id}/bindings", {"track_id": tc, "person_id": liu, "role": "CAREGIVER"})
    check("解绑后绑刘强仍被拒", code == 400 and "指定" in str(d5), f"code={code} detail={d5}")

    print("=== 一致性测试 6: 先改工单护工，再绑新护工 ===")
    code, upd = put(f"/api/care-orders/{order_id}", {"caregiver_id": liu})
    check("修改工单护工为刘强", code == 200 and upd["caregiver_id"] == liu, f"code={code}")
    code, nb = post(f"/api/tasks/{task_id}/bindings", {"track_id": tc, "person_id": liu, "role": "CAREGIVER"})
    check("绑新护工(刘强)成功", code == 200, f"code={code} detail={nb}")
    _, ist6 = get(f"/api/care-orders/{order_id}/identity-status")
    _, o6 = get(f"/api/care-orders/{order_id}")
    check("新绑定后一致且COMPLETED", ist6["consistent"] is True and o6["status"] == "COMPLETED", f"status={o6['status']}")

    print("=== 一致性测试 7: 历史 RELEASED 不影响当前状态 ===")
    _, hist = get(f"/api/tasks/{task_id}/bindings")
    released_count = sum(1 for h in hist if h["binding_status"] == "RELEASED")
    active_count = sum(1 for h in hist if h["binding_status"] == "ACTIVE")
    check("历史含RELEASED但有效绑定仍为2", released_count >= 1 and active_count == 2, f"released={released_count} active={active_count}")
    _, ist7 = get(f"/api/care-orders/{order_id}/identity-status")
    check("工单状态仍COMPLETED(不看历史)", ist7["consistent"] is True)

    print("=== 一致性测试 8: 已完成工单不可随意改人员 ===")
    code, d8 = put(f"/api/care-orders/{order_id}", {"elder_id": zhao})
    check("改老人为赵敏被拒", code == 400 and "老人绑定" in str(d8), f"code={code} detail={d8}")

    print("=== 附加非法校验 ===")
    code, _ = post(f"/api/tasks/{task_id}/bindings", {"track_id": ta, "person_id": li, "role": "CAREGIVER"})
    check("角色与类型不匹配(李明作护工)", code == 400, f"code={code}")
    code, _ = post(f"/api/tasks/{task_id}/bindings", {"track_id": ta, "person_id": 999999, "role": "CAREGIVER"})
    check("绑定不存在人员", code == 404, f"code={code}")
    code, _ = post(f"/api/tasks/{task_id}/bindings", {"track_id": 200, "person_id": liu, "role": "CAREGIVER"})
    check("跨任务/不属于本任务的track_id", code == 400, f"code={code}")
    code, _ = post(f"/api/tasks/{task_id}/bindings", {"track_id": tb, "person_id": liu, "role": "CAREGIVER"})
    check("同一track重复绑定", code in (400, 409), f"code={code}")

    print(f"\n全部通过：{passed} 项断言")
    print(json.dumps({
        "order_id": order_id, "task_id": task_id, "caregiver_id": liu, "elder_id": li,
        "track_cg": tc, "track_el": tb,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
