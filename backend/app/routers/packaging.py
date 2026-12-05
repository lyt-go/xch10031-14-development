"""装备批次分装接口：多选调度单建批次、清单签收、批检回执、场景编排与核对补领。

路由统一挂在 ``/api/equipment-packaging`` 下；本路由在 ``routers/__init__``
中先于通用资源路由注册，避免 ``/api/{module}/{entry_id}`` 把多段路径吞掉。
业务判断全部在 ``app.services.packaging``，路由只做参数透传。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from app.services.packaging import packaging_service as svc

router = APIRouter(prefix="/api/equipment-packaging", tags=["装备批次分装"])


class PackPayload(BaseModel):
    """所有分装动作的宽松载荷：不同动作取用各自字段，未用字段忽略/透传。"""

    model_config = ConfigDict(extra="allow")

    action: str | None = None
    dispatch_ids: list[Any] | None = None
    dispatch_ref: Any | None = None
    operator: str | None = None
    receiver: str | None = None
    line_ids: list[str] | None = None
    result: str | None = None
    note: str | None = None
    reason: str | None = None
    equipment_no: str | None = None
    conclusion: str | None = None
    name: str | None = None
    task_id: str | None = None
    application_id: str | None = None
    requisition_id: str | None = None
    inspection_id: str | None = None
    manifest_id: str | None = None
    allocations: list[dict[str, Any]] | None = Field(default=None)
    items: list[dict[str, Any]] | None = None


# ---------------------------------------------------------------- 读模型
@router.get("/state")
def get_state() -> dict[str, Any]:
    """分装域完整状态：批次、清单、凭条、设备台账、回执、申请/任务/回包、事件。"""
    return svc.state()


@router.get("/fires")
def list_fires() -> dict[str, Any]:
    state = svc._row()  # noqa: SLF001 - 路由层只读聚合
    return {"items": state.get("fire_contexts", [])}


@router.get("/dispatch-orders")
def list_dispatch_orders(fire_id: str | None = None) -> dict[str, Any]:
    items = svc.catalog()
    if fire_id:
        needle = fire_id.strip()
        items = [d for d in items if needle in (d["fire_id"] + d["fire_key"] + d["fire_name"])]
    return {"items": items, "total": len(items)}


@router.get("/coverage")
def all_coverage() -> dict[str, Any]:
    items = svc.all_coverage()
    return {"items": items, "total": len(items)}


@router.get("/dispatch-orders/{dispatch_ref}/coverage")
def dispatch_coverage(dispatch_ref: str) -> dict[str, Any]:
    return svc.coverage(dispatch_ref)


@router.get("/batches")
def list_batches() -> dict[str, Any]:
    return {"items": svc.list_batches(), "total": len(svc.list_batches())}


@router.get("/batches/{batch_id}")
def get_batch(batch_id: str) -> dict[str, Any]:
    batch = svc.get_batch(batch_id)
    if batch is None:
        return {"ok": False, "message": f"分装批次 {batch_id} 不存在"}
    manifests = svc.list_manifests(batch_id=batch_id)
    return {"ok": True, "batch": batch, "manifests": manifests}


@router.get("/manifests")
def list_manifests(team: str | None = None, dispatch_id: str | None = None,
                   batch_id: str | None = None) -> dict[str, Any]:
    items = svc.list_manifests(team=team, dispatch_id=dispatch_id, batch_id=batch_id)
    return {"items": items, "total": len(items)}


@router.get("/manifests/{manifest_id}")
def get_manifest(manifest_id: str) -> dict[str, Any]:
    manifest = svc.get_manifest(manifest_id)
    if manifest is None:
        return {"ok": False, "message": f"分装签领清单 {manifest_id} 不存在"}
    receipt = next((r for r in svc.list_receipts() if r.get("manifest_id") == manifest_id), None)
    return {"ok": True, "manifest": manifest, "receipt": receipt}


@router.get("/receipts")
def list_receipts(team: str | None = None, equipment_no: str | None = None) -> dict[str, Any]:
    items = svc.list_receipts(team=team, equipment_no=equipment_no)
    return {"items": items, "total": len(items)}


@router.get("/units")
def list_units() -> dict[str, Any]:
    return {"items": svc.list_units(), "total": len(svc.list_units())}


@router.post("/units")
def register_unit(payload: PackPayload) -> dict[str, Any]:
    return svc.register_unit(payload.model_dump(exclude_none=True))


@router.get("/inspections")
def list_inspections() -> dict[str, Any]:
    return {"items": svc.list_inspections(), "total": len(svc.list_inspections())}


@router.get("/requisitions")
def list_requisitions() -> dict[str, Any]:
    return {"items": svc.list_requisitions(), "total": len(svc.list_requisitions())}


@router.get("/requisitions/{requisition_id}")
def get_requisition(requisition_id: str) -> dict[str, Any]:
    req = svc.get_requisition(requisition_id)
    if req is None:
        return {"ok": False, "message": f"领用请求 {requisition_id} 不存在"}
    manifest = svc.get_manifest(req.get("supplement_manifest_id")) if req.get("supplement_manifest_id") else None
    return {"ok": True, "requisition": req, "manifest": manifest}


@router.get("/applications/{application_id}")
def get_application(application_id: str) -> dict[str, Any]:
    app = svc.get_application(application_id)
    if app is None:
        return {"ok": False, "message": f"出发申请 {application_id} 不存在"}
    state = svc._row()  # noqa: SLF001
    callbacks = [c for c in state.get("callbacks", []) if c.get("application_id") == application_id]
    gate = svc.pump_gate(state, app)
    return {"ok": True, "application": app, "callbacks": callbacks, "pump_gate": gate}


@router.get("/events")
def list_events(limit: int = 200) -> dict[str, Any]:
    items = svc.list_events(limit=limit)
    return {"items": items, "total": len(items)}


# ---------------------------------------------------------------- 动作
@router.post("/batches")
def create_batch(payload: PackPayload) -> dict[str, Any]:
    return svc.create_batch(payload.model_dump(exclude_none=True))


@router.post("/manifests/{manifest_id}/sign")
def sign_manifest(manifest_id: str, payload: PackPayload) -> dict[str, Any]:
    return svc.sign_manifest(manifest_id, payload.model_dump(exclude_none=True))


@router.post("/inspections/{inspection_id}/confirm")
def confirm_inspection(inspection_id: str, payload: PackPayload) -> dict[str, Any]:
    return svc.confirm_inspection(inspection_id, payload.model_dump(exclude_none=True))


@router.post("/applications/{application_id}/suspend-first-callback")
def suspend_callback(application_id: str, payload: PackPayload) -> dict[str, Any]:
    return svc.suspend_first_callback(application_id, payload.model_dump(exclude_none=True))


@router.post("/applications/{application_id}/joint-test")
def joint_test(application_id: str, payload: PackPayload) -> dict[str, Any]:
    return svc.run_joint_test(application_id, payload.model_dump(exclude_none=True))


@router.post("/tasks/{task_id}/complete")
def complete_task(task_id: str, payload: PackPayload) -> dict[str, Any]:
    return svc.complete_task(task_id, payload.model_dump(exclude_none=True))


@router.post("/north-check/confirm")
def confirm_north_check(payload: PackPayload) -> dict[str, Any]:
    return svc.confirm_north_check(payload.model_dump(exclude_none=True))


@router.post("/requisitions/{requisition_id}/reopen")
def reopen_requisition(requisition_id: str, payload: PackPayload) -> dict[str, Any]:
    return svc.reopen_requisition(requisition_id, payload.model_dump(exclude_none=True))


@router.post("/dispatch-orders/{dispatch_ref}/verify")
def verify_dispatch(dispatch_ref: str, payload: PackPayload) -> dict[str, Any]:
    return svc.verify_dispatch(dispatch_ref, payload.model_dump(exclude_none=True))


@router.post("/dispatch-orders/{dispatch_ref}/reapply")
def reapply_dispatch(dispatch_ref: str, payload: PackPayload) -> dict[str, Any]:
    return svc.reapply(dispatch_ref, payload.model_dump(exclude_none=True))


@router.post("/reset")
def reset_scenario() -> dict[str, Any]:
    return svc.reset_scenario()


# ------------------------------------------------- 统一中文动作入口（兼容脚本/评审驱动）
_ACTION_MAP = {
    "创建分装批次": ("batch", None),
    "多选分装": ("batch", None),
    "create_batch": ("batch", None),
    "签收清单": ("sign", "manifest_id"),
    "清单签收": ("sign", "manifest_id"),
    "sign_manifest": ("sign", "manifest_id"),
    "确认批检回执": ("inspection", "inspection_id"),
    "批检回执确认": ("inspection", "inspection_id"),
    "confirm_inspection": ("inspection", "inspection_id"),
    "挂起首次回包": ("suspend", "application_id"),
    "挂起共同申请首次回包": ("suspend", "application_id"),
    "suspend_first_callback": ("suspend", "application_id"),
    "确认北段独立检查": ("north", None),
    "交回北段检查结果": ("north", None),
    "complete_north_check": ("north", None),
    "重新打开领用请求": ("reopen", "requisition_id"),
    "重新打开原领用请求": ("reopen", "requisition_id"),
    "库管补件": ("reopen", "requisition_id"),
    "reopen_requisition": ("reopen", "requisition_id"),
    "办理共同试水": ("joint", "application_id"),
    "南北共同试水": ("joint", "application_id"),
    "run_joint_test": ("joint", "application_id"),
    "核对出发装备": ("verify", "dispatch_ref"),
    "消费清单核对": ("verify", "dispatch_ref"),
    "verify_dispatch": ("verify", "dispatch_ref"),
    "重新申请补领": ("reapply", "dispatch_ref"),
    "申请补领": ("reapply", "dispatch_ref"),
    "reapply": ("reapply", "dispatch_ref"),
    "重置场景": ("reset", None),
    "reset_scenario": ("reset", None),
}


@router.post("/commands")
def run_command(payload: PackPayload) -> dict[str, Any]:
    """按 ``action`` 中文/英文动词分派到上述用例，便于一体化脚本驱动。"""
    data = payload.model_dump(exclude_none=True)
    action = str(data.get("action") or "").strip()
    mapped = _ACTION_MAP.get(action)
    if mapped is None:
        return {"ok": False, "message": f"未知分装动作「{action}」，可用动作见 /api/equipment-packaging"}
    kind, id_field = mapped
    if kind == "batch":
        return svc.create_batch(data)
    if kind == "sign":
        return svc.sign_manifest(str(data.get(id_field) or data.get("manifest_id") or ""), data)
    if kind == "inspection":
        return svc.confirm_inspection(str(data.get(id_field) or ""), data)
    if kind == "suspend":
        return svc.suspend_first_callback(str(data.get(id_field) or ""), data)
    if kind == "north":
        return svc.confirm_north_check(data)
    if kind == "reopen":
        return svc.reopen_requisition(str(data.get(id_field) or ""), data)
    if kind == "joint":
        return svc.run_joint_test(str(data.get(id_field) or ""), data)
    if kind == "verify":
        return svc.verify_dispatch(data.get(id_field) or data.get("dispatch_ref") or "", data)
    if kind == "reapply":
        return svc.reapply(data.get(id_field) or data.get("dispatch_ref") or "", data)
    if kind == "reset":
        return svc.reset_scenario()
    return {"ok": False, "message": f"动作「{action}」尚未实现"}
