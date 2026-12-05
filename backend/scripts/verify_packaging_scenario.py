#!/usr/bin/env python3
"""东坡逃生保障线「多选调度单批次分装」验收脚本（仅标准库 + 本仓后端）。

两种运行方式：

1. 进程内直连领域服务（默认，自动使用临时 SQLite）：
     cd backend && .venv/bin/python scripts/verify_packaging_scenario.py
2. 对已启动的 HTTP 服务跑同一套关键链路：
     WORKBENCH_DB=/tmp/pkg_http.sqlite3 .venv/bin/uvicorn app.main:app --port 8012 &
     .venv/bin/python scripts/verify_packaging_scenario.py --http http://127.0.0.1:8012

脚本按任务叙述逐步核对：跨火情隔离、批检失效挂起首次回包、北段原经办人独立
交回、库管重开原请求发备用泵、南队唯一新收货、共同试水闸门、设备号独占、
签收幂等、补领待补明细、两条操作线并发不阻断。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

CHECKS: list[tuple[str, bool, str]] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    CHECKS.append((name, bool(condition), detail))
    flag = "PASS" if condition else "FAIL"
    print(f"[{flag}] {name}" + (f" — {detail}" if detail and not condition else ""))


def section(title: str) -> None:
    print(f"\n=== {title} ===")


# ---------------------------------------------------------------- 进程内模式
def run_inproc() -> int:
    db_fd, db_path = tempfile.mkstemp(prefix="pkg_scenario_", suffix=".sqlite3")
    os.close(db_fd)
    os.environ["WORKBENCH_DB"] = db_path
    # 必须在导入 app.store 之前设置环境变量。
    from app.services.packaging import packaging_service as svc  # noqa: E402

    section("0. 初始场景状态")
    s = svc.state()
    n_receipt = next(r for r in s["receipts"] if r["receipt_id"] == "RCPT-DP-N-001")
    check("北队原凭条 RCPT-DP-N-001 存在且标记 immutable", n_receipt.get("immutable") is True)
    wp001_item = next(i for i in n_receipt["items"] if i["equipment_no"] == "WP-001")
    check("原分装凭条保留 WP-001 序号", wp001_item["equipment_no"] == "WP-001")
    check("原分装凭条保留领取人周北望", wp001_item["receiver"] == "周北望"
          and n_receipt["receiver"] == "周北望")
    mf_n = svc.get_manifest("MF-DP-N-001")
    ln_n1 = next(l for l in mf_n["lines"] if l["line_id"] == "LN-N-1")
    check("北队清单 WP-001 行已签收且领取人一致",
          ln_n1["status"] == "已签收" and ln_n1["receiver"] == "周北望")
    insp = svc.get_inspection("PJ-DP-01") if hasattr(svc, "get_inspection") else \
        next(x for x in s["inspections"] if x["inspection_id"] == "PJ-DP-01")
    check("迟到批检回执 PJ-DP-01 初始待确认", insp["status"] == "已登记待确认")
    cb1 = next(c for c in s["callbacks"] if c["callback_id"] == "CB-DP-001")
    check("共同申请首次回包 CB-DP-001 初始未挂起", cb1["status"] == "已生成")
    app = svc.get_application("APP-DP-JOINT-001")
    check("出发申请已登记但未确认", app["status"] == "已登记未确认"
          and len(app["tasks"]) == 2)
    north_task = next(t for t in app["tasks"] if t["code"] == "NORTH_SEGMENT_CHECK")
    joint_task = next(t for t in app["tasks"] if t["code"] == "JOINT_WATER_TEST")
    check("北段独立任务有原经办人顾北望且允许独立先做",
          north_task["handler"] == "顾北望" and north_task["allow_independent_first"] is True)
    check("共同试水任务配置两队合格水泵闸门",
          set(joint_task["gate"]["teams"]) == {"TD-DP-N", "TD-DP-S"})
    wp003 = svc._find_unit(s, "WP-003")  # noqa: SLF001
    check("库管另有合格备用泵 WP-003 在库",
          wp003["status"] == "在库可用" and wp003["qualified"] is True)
    cat = {d["id"]: d for d in svc.catalog()}
    check("候选目录含 4/5（FR-DP-001）与 6（FR-002 同南队）",
          cat[4]["fire_key"] == "FR-DP-001" and cat[5]["fire_key"] == "FR-DP-001"
          and cat[6]["fire_key"] == "FR-002" and cat[6]["team_id"] == "TD-DP-S")

    section("1. 跨火情混装必须被拒绝（[5,6] 与 [4,6]）")
    before_batches = len(svc.list_batches())
    r = svc.create_batch({"dispatch_ids": [5, 6], "operator": "吴库安"})
    check("跨火情 [5,6] 分装被拒绝", r["ok"] is False and ("跨火情" in r["message"] or "同一火情" in r["message"]), r.get("message", ""))
    r = svc.create_batch({"dispatch_ids": [4, 6], "operator": "吴库安"})
    check("跨火情 [4,6] 分装被拒绝", r["ok"] is False and "FR-002" in r["message"], r.get("message", ""))
    check("拒绝后没有产生任何批次/清单",
          len(svc.list_batches()) == before_batches
          and len(svc.list_manifests()) == 2)
    # 同队伍但只选别的火点：允许单独成批且不得触碰 FR-DP-001 数据。
    r = svc.create_batch({"dispatch_ids": [6], "operator": "吴库安",
                          "allocations": [{"dispatch_id": 6, "requirement_id": "REQ-DP-X-PUMP",
                                           "equipment_no": "WP-004"}]})
    check("别的火点调度单可独立成批", r["ok"] is True, r.get("message", ""))
    other_batch = r["batch"]["batch_id"]
    check("跨火点批次只含 dispatch 6", r["batch"]["dispatch_ids"] == [6]
          and r["batch"]["fire_id"] == "FR-002")
    check("跨火点批次占用 WP-004 而未动 WP-003",
          svc._find_unit(svc.state(), "WP-004")["active_manifest_id"] == r["manifests"][0]["manifest_id"]
          and svc._find_unit(svc.state(), "WP-003")["status"] == "在库可用")
    # 清掉这个对照批次影响：重置回标准场景再走主链路。
    svc.reset_scenario()

    section("2. 批检回执确认 → WP-002 失效 + 首次回包挂起")
    r = svc.confirm_inspection("PJ-DP-01", {"operator": "吴库安"})
    check("确认批检回执成功", r["ok"] is True, r.get("message", ""))
    s = svc.state()
    wp002 = svc._find_unit(s, "WP-002")  # noqa: SLF001
    check("WP-002 被判定失效且不合格", wp002["status"] == "失效" and wp002["qualified"] is False)
    ln_s1 = next(l for m in s["manifests"] if m["manifest_id"] == "MF-DP-S-001"
                 for l in m["lines"] if l["line_id"] == "LN-S-1")
    check("南队原清单泵行 LN-S-1 置失效并带回执原因",
          ln_s1["status"] == "失效" and "PJ-DP-01" in str(ln_s1.get("reason")))
    cb1 = next(c for c in s["callbacks"] if c["callback_id"] == "CB-DP-001")
    check("共同申请首次回包已挂起且记录原因/操作人",
          cb1["status"] == "已挂起" and cb1["suspend_operator"] == "吴库安" and cb1.get("reason"))
    app = svc.get_application("APP-DP-JOINT-001")
    jt = next(t for t in app["tasks"] if t["code"] == "JOINT_WATER_TEST")
    req = svc.get_requisition("REQ-DP-S-001")
    check("共同试水任务进入条件不足挂起", jt["status"] == "条件不足-挂起")
    check("南队原领用请求转为批次失效-待重新打开", req["status"] == "批次失效-待重新打开")
    # 幂等：再次确认不报错、不重复事件副作用。
    r2 = svc.confirm_inspection("PJ-DP-01", {"operator": "吴库安"})
    check("批检回执重复确认幂等", r2["ok"] is True and r2.get("duplicated") is True)

    section("3. 并发核对：北段原经办人交回 ‖ 库管重开请求+南队签备用泵")
    # 用两个线程同时走两条操作线，验证互不阻断、无死锁、无丢失更新。
    errors: list[Exception] = []
    results: dict[str, dict] = {}

    def north_track() -> None:
        try:
            results["north"] = svc.complete_task(
                "TASK-DP-N-CHECK",
                {"operator": "顾北望",
                 "result": "北段独立检查完成：逃生通道、取水点与 WP-001 泵站点位正常，结果交回指挥席"})
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    def south_track() -> None:
        try:
            reopen = svc.reopen_requisition(
                "REQ-DP-S-001", {"operator": "吴库安", "equipment_no": "WP-003"})
            results["reopen"] = reopen
            mf_id = reopen["manifest"]["manifest_id"]
            results["sign"] = svc.sign_manifest(
                mf_id, {"receiver": "林南溪", "operator": "林南溪"})
            # 重复签收：必须幂等且不产生第二份收货。
            results["sign_again"] = svc.sign_manifest(
                mf_id, {"receiver": "林南溪", "operator": "林南溪"})
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    t1 = threading.Thread(target=north_track)
    t2 = threading.Thread(target=south_track)
    t1.start(); t2.start(); t1.join(timeout=30); t2.join(timeout=30)
    check("两条操作线并发均无异常", not errors, repr(errors))
    check("北段原经办人确认成功", results.get("north", {}).get("ok") is True,
          results.get("north", {}).get("message", ""))
    check("库管重新打开原领用请求成功", results.get("reopen", {}).get("ok") is True,
          results.get("reopen", {}).get("message", ""))
    check("补件确认责任明确落在库管吴库安、待领责任为林南溪",
          results.get("reopen", {}).get("responsibility", {}).get("replenish_confirm_owner", "").startswith("吴库安")
          and "林南溪" in results.get("reopen", {}).get("responsibility", {}).get("pickup_owner", ""))
    check("南队签备用泵成功", results.get("sign", {}).get("ok") is True,
          results.get("sign", {}).get("message", ""))
    check("重复签收幂等且不重复出凭条", results.get("sign_again", {}).get("ok") is True
          and results["sign_again"].get("duplicated") is True)

    s = svc.state()
    north_task = next(t for a in s["applications"] for t in a["tasks"]
                     if t["task_id"] == "TASK-DP-N-CHECK")
    check("北段任务由原经办人顾北望交回结果",
          north_task["status"] == "已交回" and north_task["operator"] == "顾北望" and north_task["result"])
    supp_mf_id = results["reopen"]["manifest"]["manifest_id"]
    supp_mf = svc.get_manifest(supp_mf_id)
    supp_line = supp_mf["lines"][0]
    check("补充分装清单只含南队待补泵行且分配 WP-003",
          len(supp_mf["lines"]) == 1 and supp_line["equipment_no"] == "WP-003"
          and supp_line["status"] == "已签收" and supp_line["receiver"] == "林南溪")
    wp003 = svc._find_unit(s, "WP-003")  # noqa: SLF001
    check("WP-003 台账转为南队林南溪已签收",
          wp003["status"] == "已签收" and wp003["holder"] == "林南溪"
          and wp003["team_id"] == "TD-DP-S")

    section("4. 收货凭条唯一性与原凭条保留")
    north_receipts = [r for r in s["receipts"] if r["team_id"] == "TD-DP-N"
                      and any(i.get("equipment_no") == "WP-001" for i in r["items"])]
    south_spare_receipts = [r for r in s["receipts"]
                             if any(i.get("equipment_no") == "WP-003" for i in r["items"])]
    check("北队 WP-001 原收货凭条只有一份且内容未被改写",
          len(north_receipts) == 1 and north_receipts[0]["receipt_id"] == "RCPT-DP-N-001"
          and north_receipts[0]["receiver"] == "周北望"
          and north_receipts[0]["items"][0]["equipment_no"] == "WP-001")
    check("南队 WP-003 新收货凭条只有一份", len(south_spare_receipts) == 1
          and south_spare_receipts[0]["receiver"] == "林南溪"
          and south_spare_receipts[0]["receipt_id"] == f"RCPT-{supp_mf_id.replace('MF-', '')}")
    # 设备号独占：WP-003 只出现在一张有效清单。
    occupants = []
    for m in s["manifests"]:
        for l in m["lines"]:
            if l.get("equipment_no") == "WP-003" and l.get("status") not in {"失效", "已取消"}:
                occupants.append(m["manifest_id"])
    check("WP-003 仅被一张清单占用", occupants == [supp_mf_id], str(occupants))
    wp001_occupants = [m["manifest_id"] for m in s["manifests"] for l in m["lines"]
                      if l.get("equipment_no") == "WP-001" and l.get("status") not in {"失效"}]
    check("WP-001 仍只在北队原清单", wp001_occupants == ["MF-DP-N-001"], str(wp001_occupants))

    section("5. 核对出发装备：待补明细 → 领足")
    cov_s_before = svc.coverage(5)
    # 此时南队备用泵已签，应已领足；另在重置后的独立状态里验证待补形态。
    check("DO-DP-S 经原清单失效行+补充分单后核对领足", cov_s_before["complete"] is True,
          json.dumps(cov_s_before["missing"], ensure_ascii=False))
    cov_n = svc.coverage(4)
    check("DO-DP-N 北队出发装备核对领足", cov_n["complete"] is True)
    chk = svc.verify_dispatch(5, {"operator": "核对席"})
    check("消费清单核对动作留痕", chk["ok"] is True and chk["check"]["consumed_manifest_ids"])

    section("6. 办理南北共同试水 → 申请确认 + 新回包，首次回包保留挂起")
    gate = svc.pump_gate(s, app)
    check("共同试水闸门判定两队合格水泵齐备", gate["ready"] is True, json.dumps(gate, ensure_ascii=False))
    r = svc.run_joint_test("APP-DP-JOINT-001", {"operator": "沈指挥"})
    check("共同试水办理成功且申请确认", r["ok"] is True and r["application"]["status"] == "已确认",
          r.get("message", ""))
    s = svc.state()
    cb1 = next(c for c in s["callbacks"] if c["callback_id"] == "CB-DP-001")
    cb2 = next(c for c in s["callbacks"] if c.get("seq") == 2)
    check("首次回包 CB-DP-001 仍为挂起（历史保留）", cb1["status"] == "已挂起")
    check("共同试水后出具第二份回包且已回包", cb2["status"] == "已回包" and "WP-001" in cb2["result"]
          and "WP-003" in cb2["result"])
    req = svc.get_requisition("REQ-DP-S-001")
    check("南队原领用请求随新收货闭环办结", req["status"] == "已办结")
    r = svc.run_joint_test("APP-DP-JOINT-001", {"operator": "沈指挥"})
    check("共同试水重复办理幂等", r["ok"] is True and r.get("duplicated") is True)

    section("7. 待补明细与重新申请（重置后的未补状态）")
    svc.reset_scenario()
    cov_s = svc.coverage(5)
    pump_row = next(r for r in cov_s["requirements"] if r["requirement_id"] == "REQ-DP-S-PUMP")
    check("重置后 DO-DP-S 水泵项显示待补且有明细",
          cov_s["complete"] is False and pump_row["shortage_qty"] == 1
          and any("WP-002" in d for d in pump_row["details"]), json.dumps(pump_row, ensure_ascii=False))
    r = svc.reapply(5, {"operator": "林南溪", "reason": "南队泵批检失效，申请补领"})
    check("重新申请复用原领用请求 REQ-DP-S-001",
          r["ok"] is True and r["requisition"]["requisition_id"] == "REQ-DP-S-001", r.get("message", ""))
    cov_x = svc.coverage(6)
    check("别的火点 DO-DP-S-X 无清单时可见全部待补明细并可申请",
          cov_x["complete"] is False and cov_x["shortage_count"] == 2)
    r = svc.reapply(6, {"operator": "林南溪"})
    check("跨火点指令重新申请生成独立补领请求", r["ok"] is True and r["reapplied"] is True,
          r.get("message", ""))

    section("8. 设备号双重占用防护（新建批次路径）")
    r = svc.create_batch({"dispatch_ids": [4], "operator": "吴库安",
                          "allocations": [{"dispatch_id": 4, "requirement_id": "REQ-DP-N-PUMP",
                                           "equipment_no": "WP-001"}]})
    check("把已签收的 WP-001 再分装给北队新清单被拒绝", r["ok"] is False and "WP-001" in r["message"],
          r.get("message", ""))
    r = svc.create_batch({"dispatch_ids": [4], "operator": "吴库安",
                          "allocations": [{"dispatch_id": 4, "requirement_id": "REQ-DP-N-PUMP",
                                           "equipment_no": "WP-003"}]})
    check("WP-003 可分配给新批次（当前在库）", r["ok"] is True, r.get("message", ""))
    new_mf = r["manifests"][0]
    r2 = svc.create_batch({"dispatch_ids": [5], "operator": "吴库安",
                           "allocations": [{"dispatch_id": 5, "requirement_id": "REQ-DP-S-PUMP",
                                            "equipment_no": "WP-003"}]})
    check("同一 WP-003 再分配给南队另一清单被拒绝（不得同时两支队可签收）",
          r2["ok"] is False and "不能同时处于两支队" in r2["message"], r2.get("message", ""))
    sign_r = svc.sign_manifest(new_mf["manifest_id"], {"receiver": "新北队领取人"})
    check("新清单签收成功", sign_r["ok"] is True, sign_r.get("message", ""))
    rcpts = [x for x in svc.state()["receipts"] if x["manifest_id"] == new_mf["manifest_id"]]
    sign_r2 = svc.sign_manifest(new_mf["manifest_id"], {"receiver": "新北队领取人"})
    check("新清单重复签收不新增凭条", sign_r2.get("duplicated") is True
          and len([x for x in svc.state()["receipts"] if x["manifest_id"] == new_mf["manifest_id"]]) == 1)
    check("凭条总数中北队 WP-001 原凭条仍只有一份",
          len([x for x in svc.state()["receipts"] if x["receipt_id"] == "RCPT-DP-N-001"]) == 1)

    # 清理临时库。
    try:
        os.unlink(db_path)
    except OSError:
        pass
    return _summary()


# ---------------------------------------------------------------- HTTP 模式
def run_http(base: str) -> int:
    def get(path: str) -> dict:
        with urllib.request.urlopen(base + path, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def post(path: str, body: dict) -> dict:
        req = urllib.request.Request(
            base + path, data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:  # pragma: no cover
            return {"ok": False, "message": f"HTTP {exc.code}: {exc.read().decode('utf-8')[:200]}"}

    section("HTTP 0. 健康与初始状态")
    health = get("/api/health")
    check("健康检查 ok", health.get("ok") is True, str(health))
    s = get("/api/equipment-packaging/state")
    check("HTTP 状态含 2 张初始清单与 WP-001 原凭条",
          len(s["manifests"]) == 2 and any(r["receipt_id"] == "RCPT-DP-N-001" for r in s["receipts"]))

    section("HTTP 1. 跨火情拒绝")
    r = post("/api/equipment-packaging/batches", {"dispatch_ids": [5, 6], "operator": "吴库安"})
    check("HTTP 跨火情混装 ok=false", r.get("ok") is False and ("跨火情" in r.get("message", "") or "同一火情" in r.get("message", "")),
          r.get("message", ""))

    section("HTTP 2. 回执确认 → 挂起首次回包")
    r = post("/api/equipment-packaging/inspections/PJ-DP-01/confirm", {"operator": "吴库安"})
    check("HTTP 确认批检回执", r.get("ok") is True, r.get("message", ""))
    app = get("/api/equipment-packaging/applications/APP-DP-JOINT-001")
    cb1 = next(c for c in app["callbacks"] if c["callback_id"] == "CB-DP-001")
    check("HTTP 首次回包已挂起", cb1["status"] == "已挂起")

    section("HTTP 3. 北段独立检查（原经办人）")
    r = post("/api/equipment-packaging/tasks/TASK-DP-N-CHECK/complete",
             {"operator": "顾北望", "result": "北段独立检查完成并交回结果"})
    check("HTTP 北段任务交回", r.get("ok") is True and r["task"]["operator"] == "顾北望",
          r.get("message", ""))

    section("HTTP 4. 库管重开原请求 → 南队签 WP-003")
    r = post("/api/equipment-packaging/requisitions/REQ-DP-S-001/reopen",
             {"operator": "吴库安", "equipment_no": "WP-003"})
    check("HTTP 库管重开请求并配发 WP-003", r.get("ok") is True, r.get("message", ""))
    mf_id = r["manifest"]["manifest_id"]
    r = post(f"/api/equipment-packaging/manifests/{mf_id}/sign",
             {"receiver": "林南溪", "operator": "林南溪"})
    check("HTTP 南队签备用泵", r.get("ok") is True and r["receipt"]["receiver"] == "林南溪",
          r.get("message", ""))
    r2 = post(f"/api/equipment-packaging/manifests/{mf_id}/sign",
              {"receiver": "林南溪"})
    check("HTTP 重复签收幂等", r2.get("duplicated") is True)

    section("HTTP 5. 核对 + 共同试水")
    cov = get("/api/equipment-packaging/dispatch-orders/5/coverage")
    check("HTTP DO-DP-S 核对领足", cov["complete"] is True, json.dumps(cov["missing"], ensure_ascii=False))
    r = post("/api/equipment-packaging/applications/APP-DP-JOINT-001/joint-test",
             {"operator": "沈指挥"})
    check("HTTP 共同试水成功、申请确认", r.get("ok") is True and r["application"]["status"] == "已确认",
          r.get("message", ""))
    s = get("/api/equipment-packaging/state")
    south_new = [r for r in s["receipts"] if any(i.get("equipment_no") == "WP-003" for i in r["items"])]
    north_old = [r for r in s["receipts"] if r["receipt_id"] == "RCPT-DP-N-001"]
    check("HTTP 北队原收货一份、南队新收货一份", len(north_old) == 1 and len(south_new) == 1)
    cb1 = next(c for c in s["callbacks"] if c["callback_id"] == "CB-DP-001")
    cb2 = next(c for c in s["callbacks"] if c.get("seq") == 2)
    check("HTTP 首次回包保留挂起、第二回包已回", cb1["status"] == "已挂起" and cb2["status"] == "已回包")

    section("HTTP 6. 统一中文命令入口")
    r = post("/api/equipment-packaging/commands", {"action": "核对出发装备", "dispatch_ref": 4})
    check("HTTP /commands 中文动作可用", r.get("ok") is True and r["coverage"]["complete"] is True,
          r.get("message", ""))
    return _summary()


def _summary() -> int:
    failed = [name for name, ok, _ in CHECKS if not ok]
    print(f"\n========== 验收汇总：{len(CHECKS) - len(failed)}/{len(CHECKS)} 通过 ==========")
    if failed:
        print("失败项：")
        for name in failed:
            print(" -", name)
        return 1
    print("全部验收断言通过。")
    return 0


def main() -> int:
    if "--http" in sys.argv:
        base = sys.argv[sys.argv.index("--http") + 1].rstrip("/")
        return run_http(base)
    return run_inproc()


if __name__ == "__main__":
    raise SystemExit(main())
