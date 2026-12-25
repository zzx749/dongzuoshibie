"""第六阶段身份配对核查（真实数据，task14）。

验证：交互分析只使用绑定身份组合；指定人员缺失时不得用其他 track 替代；
summary 只统计指定组合；重算保持配对一致；改绑后重算使用最新绑定。
用法（后端已启动）：../.venv/Scripts/python.exe tests/test_interaction_pairing.py
"""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.session import SessionLocal  # noqa: E402
from app.models import Detection  # noqa: E402

BASE = "http://127.0.0.1:8000"
TASK = 14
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


def fetch_all_interactions(task_id):
    items = []
    page = 1
    while True:
        _, r = req("GET", f"/api/tasks/{task_id}/interactions?page_size=500&page={page}")
        items += r["items"]
        if len(items) >= r["total"]:
            break
        page += 1
    return items


def release_elder(task_id):
    _, binds = req("GET", f"/api/tasks/{task_id}/bindings?status=ACTIVE")
    for b in binds:
        if b["role"] == "ELDER":
            req("POST", f"/api/tasks/{task_id}/bindings/{b['id']}/release")


def main():
    # 1) 当前绑定
    _, binds = req("GET", f"/api/tasks/{TASK}/bindings?status=ACTIVE")
    active = {b["role"]: b for b in binds}
    check("当前绑定: 护工track1/老人track49",
          active.get("CAREGIVER", {}).get("track_id") == 1 and active.get("ELDER", {}).get("track_id") == 49,
          f"cg={active.get('CAREGIVER',{}).get('track_id')} el={active.get('ELDER',{}).get('track_id')}")

    # 2) 全部记录身份配对一致
    items = fetch_all_interactions(TASK)
    check("全部记录数>0", len(items) > 0, f"n={len(items)}")
    bad = [r for r in items if r["caregiver_track_id"] != 1 or r["elder_track_id"] != 49]
    check("所有记录身份配对均为(1,49)", len(bad) == 0, f"不一致={len(bad)}")

    # 3) track49缺失但track363存在 → 不得用363替代
    s = SessionLocal()
    m = {}
    for fi, tid in s.query(Detection.frame_index, Detection.track_id).filter(
        Detection.task_id == TASK, Detection.track_id.isnot(None)
    ).all():
        m.setdefault(fi, set()).add(tid)
    sub_frames = [fi for fi, t in m.items() if 1 in t and 363 in t and 49 not in t]
    check("存在 track1+363 且 track49 缺失的帧", len(sub_frames) > 0, f"n={len(sub_frames)}")
    sample = sub_frames[0]
    _, rec = req("GET", f"/api/tasks/{TASK}/frames/{sample}/interaction")
    check("缺失帧记录仍(1,49)且标记ELDER_MISSING(未用363替代)",
          rec["elder_track_id"] == 49 and rec["elder_track_id"] != 363
          and rec["reason"] == "ELDER_MISSING" and rec["is_observed"] is False,
          f"reason={rec['reason']} elder={rec['elder_track_id']}")
    s.close()

    # 4) summary 只统计指定组合
    _, summ = req("GET", f"/api/tasks/{TASK}/interactions/summary")
    check("summary总帧数与记录一致", summ["total_frames"] == len(items), f"{summ['total_frames']} vs {len(items)}")

    # 5) 重算后配对一致
    req("POST", f"/api/tasks/{TASK}/interactions/analyze")
    items2 = fetch_all_interactions(TASK)
    bad2 = [r for r in items2 if r["caregiver_track_id"] != 1 or r["elder_track_id"] != 49]
    check("重算后仍全为(1,49)", len(bad2) == 0, f"不一致={len(bad2)}")

    # 6) 改绑老人为363 → 重算必须使用最新绑定；随后恢复(1,49)
    try:
        release_elder(TASK)
        code, b = req("POST", f"/api/tasks/{TASK}/bindings", {"track_id": 363, "person_id": 2, "role": "ELDER"})
        check("改绑老人为track363", code == 200, f"code={code}")
        req("POST", f"/api/tasks/{TASK}/interactions/analyze")
        items3 = fetch_all_interactions(TASK)
        bad3 = [r for r in items3 if r["caregiver_track_id"] != 1 or r["elder_track_id"] != 363]
        check("改绑363后重算全为(1,363)", len(bad3) == 0 and len(items3) == len(items), f"不一致={len(bad3)}")
    finally:
        release_elder(TASK)
        req("POST", f"/api/tasks/{TASK}/bindings", {"track_id": 49, "person_id": 2, "role": "ELDER"})
        req("POST", f"/api/tasks/{TASK}/interactions/analyze")
        items4 = fetch_all_interactions(TASK)
        bad4 = [r for r in items4 if r["caregiver_track_id"] != 1 or r["elder_track_id"] != 49]
        check("恢复(1,49)后重算全为(1,49)", len(bad4) == 0, f"不一致={len(bad4)}")

    print(f"\n全部通过：{PASS} 项断言")


if __name__ == "__main__":
    main()
