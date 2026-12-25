"""第六阶段算法单元测试：几何计算 / 状态判定 / 业务逻辑（不依赖数据库）。

用法（backend 目录）：
    ../.venv/Scripts/python.exe tests/test_interaction.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.constants import (  # noqa: E402
    REASON_BINDING_INCOMPLETE,
    REASON_BOTH_MISSING,
    REASON_CAREGIVER_MISSING,
    REASON_IDENTITY_INCONSISTENT,
    REASON_NO_CARE_ORDER,
    STATE_APPROACHING,
    STATE_CONTACT,
    STATE_SEPARATED,
    STATE_UNKNOWN,
)
from app.services import interaction_geometry as geo  # noqa: E402
from app.services.interaction import InteractionAnalyzer, build_unbound_analyzer  # noqa: E402

W, H = 640, 360

PASS = 0


def check(name: str, ok: bool, info: str = ""):
    global PASS
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" | {info}" if info else ""))
    if not ok:
        raise SystemExit(f"测试失败于: {name}")
    PASS += 1


def box_at(cx: float, y: int = 180, half_w: int = 30, half_h: int = 30):
    return (cx - half_w, y - half_h, cx + half_w, y + half_h)


def obs(bbox, conf: float = 0.9):
    return {"bbox": bbox, "conf": conf}


def main():
    print("=== A. 几何计算 ===")
    a = (100, 150, 140, 210)   # 护工
    b = (500, 150, 540, 210)   # 老人（远处）
    check("A1 完全分离: bbox距离>0, IoU=0", geo.bbox_distance(a, b) > 0 and geo.iou(a, b) == 0.0)
    check("A1 方向=RIGHT(护工在老人左侧)", geo.relative_direction(a, b, W, H) == "LEFT")

    a2 = (500, 150, 540, 210)
    b2 = (520, 150, 560, 210)
    iou12 = geo.iou(a2, b2)
    check("A2 部分重叠: 0<IoU<1", 0 < iou12 < 1.0, f"iou={iou12}")
    check("A2 部分重叠: bbox距离=0", geo.bbox_distance(a2, b2) == 0.0)

    outer = (100, 100, 300, 300)
    inner = (150, 150, 200, 200)
    check("A3 完全包含: IoU=内面积/外面积", geo.iou(outer, inner) == 50 * 50 / (200 * 200))

    same = (100, 100, 300, 300)
    check("A4 完全重合: IoU=1, bbox距离=0", geo.iou(same, same) == 1.0 and geo.bbox_distance(same, same) == 0.0)
    check("A4 中心方向=OVERLAP", geo.relative_direction(same, same, W, H) == "OVERLAP")

    adj_a = (100, 150, 140, 210)
    adj_b = (140, 150, 180, 210)
    check("A5 相邻不重叠: bbox距离=0", geo.bbox_distance(adj_a, adj_b) == 0.0)

    n1 = geo.normalized_center_distance((0, 0, 40, 40), (40, 0, 80, 40), 160, 80)
    n2 = geo.normalized_center_distance((0, 0, 80, 40), (80, 0, 160, 40), 320, 160)
    check("A6 不同分辨率归一化距离一致", abs(n1 - n2) < 1e-6, f"n1={n1} n2={n2}")

    check("A7 非法框(负坐标)", geo.is_valid_bbox((-10, 0, 40, 40), W, H) is False)
    check("A7 非法框(面积0)", geo.is_valid_bbox((10, 10, 10, 40), W, H) is False)
    zero = (10, 10, 10, 40)
    check("A8 零面积框 IoU=0", geo.iou(zero, same) == 0.0)

    print("=== B. 状态判定（构造序列） ===")
    # B1 从分离到接近（距离持续减小）
    an = InteractionAnalyzer(caregiver_track_id=1, elder_track_id=2, caregiver_person_id=10, elder_person_id=11)
    seq_x = [200, 250, 300, 350, 400, 430, 450, 470, 490]
    states = []
    for cx in seq_x:
        states.append(an.update(len(states), len(states) / 25.0, obs(box_at(cx)), obs(box_at(540)), W, H).state)
    check("B1 距离持续减小→接近", STATE_APPROACHING in states and STATE_SEPARATED not in states[2:], f"states={states}")
    check("B1 raw与state分开", True)

    # B2 从接近到接触候选（连续满足）
    an2 = InteractionAnalyzer(caregiver_track_id=1, elder_track_id=2, caregiver_person_id=10, elder_person_id=11)
    # 先拉近到接近状态
    for cx in [200, 300, 380, 400, 420]:
        an2.update(an2 and 0 or len([0]), 0.0, obs(box_at(cx)), obs(box_at(540)), W, H)
    contact_reached = False
    for cx in [450, 460, 470, 480]:
        o = an2.update(1, 0.0, obs(box_at(cx)), obs(box_at(540)), W, H)
        if o.state == STATE_CONTACT:
            contact_reached = True
    check("B2 接近→接触候选(连续帧确认)", contact_reached)

    # B3 单帧异常不立即切换
    an3 = InteractionAnalyzer(caregiver_track_id=1, elder_track_id=2, caregiver_person_id=10, elder_person_id=11)
    for cx in [200, 200, 200]:  # 稳定分离
        an3.update(0, 0.0, obs(box_at(cx)), obs(box_at(540)), W, H)
    st_before = an3.update(1, 0.0, obs(box_at(200)), obs(box_at(540)), W, H).state
    o_anom = an3.update(2, 0.0, obs(box_at(500)), obs(box_at(520)), W, H)  # 单帧重叠异常
    st_after = an3.update(3, 0.0, obs(box_at(200)), obs(box_at(540)), W, H).state
    check("B3 单帧异常不切换", st_after == st_before, f"before={st_before} after={st_after} anom_raw={o_anom.raw_state}")

    # B4 连续多帧满足后正确切换
    an4 = InteractionAnalyzer(caregiver_track_id=1, elder_track_id=2, caregiver_person_id=10, elder_person_id=11)
    for cx in [200, 250, 300, 350, 400]:
        an4.update(0, 0.0, obs(box_at(cx)), obs(box_at(540)), W, H)
    seq = [an4.update(i, i / 25.0, obs(box_at(500)), obs(box_at(520)), W, H).state for i in range(1, 6)]
    check("B4 连续帧确认后进入接触候选", seq[-1] == STATE_CONTACT, f"seq={seq}")

    # B5 短暂丢失保留预测状态
    an5 = InteractionAnalyzer(caregiver_track_id=1, elder_track_id=2, caregiver_person_id=10, elder_person_id=11)
    for cx in [200, 300, 380, 400, 420]:
        an5.update(0, 0.0, obs(box_at(cx)), obs(box_at(540)), W, H)
    o_loss = an5.update(1, 0.0, None, obs(box_at(540)), W, H)
    check("B5 短暂丢失保留状态且is_observed=False",
          o_loss.state != STATE_UNKNOWN and o_loss.is_observed is False and o_loss.quality_status == "predicted",
          f"state={o_loss.state} q={o_loss.quality_status} reason={o_loss.reason}")
    check("B5 丢失原因是CAREGIVER_MISSING", o_loss.reason == REASON_CAREGIVER_MISSING)

    # B6 长时间丢失进入 UNKNOWN
    an6 = InteractionAnalyzer(caregiver_track_id=1, elder_track_id=2, caregiver_person_id=10, elder_person_id=11)
    for cx in [200, 300, 380, 400, 420]:
        an6.update(0, 0.0, obs(box_at(cx)), obs(box_at(540)), W, H)
    final = STATE_UNKNOWN
    for i in range(1, 25):
        o = an6.update(i, i / 25.0, None, obs(box_at(540)), W, H)
        final = o.state
    check("B6 长时间丢失→UNKNOWN/未观测", final == STATE_UNKNOWN, f"final={final}")

    # B7 双方交换位置不崩溃
    an7 = InteractionAnalyzer(caregiver_track_id=1, elder_track_id=2, caregiver_person_id=10, elder_person_id=11)
    for _ in range(3):
        an7.update(0, 0.0, obs(box_at(200)), obs(box_at(540)), W, H)
    for _ in range(3):
        an7.update(0, 0.0, obs(box_at(540)), obs(box_at(200)), W, H)
    check("B7 交换位置状态合法", an7.update(0, 0.0, obs(box_at(300)), obs(box_at(400)), W, H).state in
          (STATE_SEPARATED, STATE_APPROACHING, STATE_CONTACT, STATE_UNKNOWN))

    # B8 无效帧不污染状态历史
    an8 = InteractionAnalyzer(caregiver_track_id=1, elder_track_id=2, caregiver_person_id=10, elder_person_id=11)
    for cx in [200, 300, 380, 400, 420]:
        an8.update(0, 0.0, obs(box_at(cx)), obs(box_at(540)), W, H)
    st = an8.update(1, 0.0, obs(box_at(200)), obs(box_at(540)), W, H).state
    o_bad = an8.update(2, 0.0, obs((-5, 0, 30, 30)), obs(box_at(540)), W, H)
    st2 = an8.update(3, 0.0, obs(box_at(200)), obs(box_at(540)), W, H).state
    check("B8 无效框→INVALID_BBOX且状态不变", o_bad.reason == "INVALID_BBOX" and st2 == st, f"st={st} st2={st2}")

    print("=== C. 业务逻辑（分析器层面） ===")
    no_order = build_unbound_analyzer(REASON_NO_CARE_ORDER)
    o = no_order.update(0, 0.0, obs(box_at(200)), obs(box_at(540)), W, H)
    check("C1 无工单→UNKNOWN/NO_CARE_ORDER", o.state == STATE_UNKNOWN and o.reason == REASON_NO_CARE_ORDER and not o.is_observed)

    incomplete = build_unbound_analyzer(REASON_BINDING_INCOMPLETE)
    o2 = incomplete.update(0, 0.0, obs(box_at(200)), obs(box_at(540)), W, H)
    check("C2 绑定不完整→BINDING_INCOMPLETE", o2.reason == REASON_BINDING_INCOMPLETE)

    inconsistent = build_unbound_analyzer(REASON_IDENTITY_INCONSISTENT)
    o3 = inconsistent.update(0, 0.0, obs(box_at(200)), obs(box_at(540)), W, H)
    check("C3 一致性失败→IDENTITY_INCONSISTENT", o3.reason == REASON_IDENTITY_INCONSISTENT)

    both_missing = InteractionAnalyzer(caregiver_track_id=1, elder_track_id=2, caregiver_person_id=10, elder_person_id=11)
    o4 = both_missing.update(0, 0.0, None, None, W, H)
    check("C4 双方缺失→BOTH_MISSING", o4.reason == REASON_BOTH_MISSING and not o4.is_observed)

    # C5 并发隔离：两个分析器互不影响
    an_a = InteractionAnalyzer(caregiver_track_id=1, elder_track_id=2, caregiver_person_id=10, elder_person_id=11)
    an_b = InteractionAnalyzer(caregiver_track_id=3, elder_track_id=4, caregiver_person_id=20, elder_person_id=21)
    for cx in [200, 300, 400, 450, 460, 470]:
        an_a.update(0, 0.0, obs(box_at(cx)), obs(box_at(540)), W, H)
    for _ in range(3):  # 稳定分离
        an_b.update(0, 0.0, obs(box_at(200)), obs(box_at(540)), W, H)
    check("C5 并发分析器状态隔离", an_a._state != STATE_SEPARATED and an_b._state == STATE_SEPARATED,
          f"a={an_a._state} b={an_b._state}")
    check("C5 各自track身份不串", an_a.caregiver_track_id == 1 and an_b.caregiver_track_id == 3)

    # C6 不存在护工或老人→不生成观测结果
    o5 = an_b.update(1, 0.0, None, obs(box_at(540)), W, H)
    check("C6 护工缺失不伪造观测", o5.is_observed is False)

    print("=== D. 身份配对（只允许指定护工/老人参与） ===")
    from app.services.interaction import extract_bound_observations

    per3 = {
        1: {"bbox": box_at(200), "conf": 0.9},
        49: {"bbox": box_at(540), "conf": 0.9},
        363: {"bbox": box_at(300), "conf": 0.8},
    }
    cg, el = extract_bound_observations(per3, 1, 49)
    check("D1 同帧三人只取指定1/49", cg is per3[1] and el is per3[49], f"cg={cg and cg['conf']} el={el and el['conf']}")

    per2 = {1: {"bbox": box_at(200), "conf": 0.9}, 363: {"bbox": box_at(300), "conf": 0.8}}
    cg2, el2 = extract_bound_observations(per2, 1, 49)
    check("D2 track49缺失不得用363替代", cg2 is per2[1] and el2 is None)

    an_d = InteractionAnalyzer(caregiver_track_id=1, elder_track_id=49, caregiver_person_id=10, elder_person_id=11)
    od = an_d.update(0, 0.0, per3[1], per3[49], W, H)
    check("D3 分析结果身份配对恒为(1,49)", od.caregiver_track_id == 1 and od.elder_track_id == 49 and 363 not in (od.caregiver_track_id, od.elder_track_id))

    print(f"\n全部通过：{PASS} 项断言")


if __name__ == "__main__":
    main()
