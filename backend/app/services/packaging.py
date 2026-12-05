"""装备批次分装领域服务。

能力：在「装备使用」域内新增 *多选调度单 → 按批次分装 → 各队分装签领清单 →
签收凭条* 的完整链路，并承载东坡逃生保障线（北段/南段）的处置编排：

* 一次分装只能勾选同一火情（``关联火情`` 编码一致）的调度指令，跨火点（哪怕是
  同一支队伍）一律拒绝；
* 同一设备号在任一未失效清单行上唯一占用，不能同时出现在两支队可签收的有效
  分装清单中；
* 签收按清单行幂等，凭条（尤其北队 WP-001 原凭条）只追加、不改写，
  北队原收货与南队备用泵新收货各只有一份；
* 迟到批检回执确认 → 失效泵行 + 挂起共同申请首次回包；北段独立检查由原经办人
  单独交回，与南队补泵两条操作线互不阻断（各自独立事务，SQLite 写锁串行但不
  互等业务聚合）；
* 库管重新打开原领用请求并补发合格备用泵，补件确认责任落在库管，南队领取人
  签领后共同试水闸门才放开。

所有聚合数据保存在 ``equip_packaging`` 模块的单一 JSON 文档中，
``store.edit`` 提供整文档读改写事务与 ``BEGIN IMMEDIATE`` 写锁。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Callable

from app.packaging_seed import fresh_packaging_state
from app.seed import SEED_ROWS
from app.services.base import BaseModuleService
from app.store import store

MODULE = "equip_packaging"

# 清单行可签收状态；已签收行同样参与设备占用校验（设备已在某队手中）。
SIGNABLE_STATUSES = {"待配发", "待签收", "已分配"}
ACTIVE_LINE_STATUSES = {"待配发", "待签收", "已分配", "已签收", "部分签收"}
VOID_LINE_STATUSES = {"失效", "已取消", "已退回"}
DONE_TASK_STATUSES = {"已完成", "已交回"}


class PackagingError(Exception):
    """业务规则校验失败；事务回滚，路由层转换为 ``ok=False`` 回执。"""


def pick_field(payload: dict[str, Any], *keys: str, default: Any = None) -> Any:
    """按候选字段名取第一个非空值，兼容脚本/界面使用的不同命名。"""
    for key in keys:
        value = payload.get(key)
        if value is not None and str(value).strip() != "":
            return value
    return default


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


_FIRE_CODE_RE = re.compile(r"^\s*([A-Za-z]{1,8}-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*)")
_SERIAL_RE = re.compile(r"[A-Za-z]{1,4}-?\d{3,}[A-Za-z0-9-]*")
_QTY_SPLIT_RE = re.compile(r"[、,，;；\n]+")
_QTY_TOKEN_RE = re.compile(
    r"^\s*(?P<name>.*?)\s*(?:[×xX*＊]\s*)?(?P<qty>\d+)?\s*(?P<unit>[台套把辆条个只具箱包件双])?\s*$"
)


def fire_key_of(fire_raw: str) -> str:
    """从「FR-DP-001（东坡逃生保障线）」这类文本提取稳定火情键。"""
    text = str(fire_raw or "").strip()
    match = _FIRE_CODE_RE.match(text)
    return match.group(1) if match else text


def normalize_item_name(name: str) -> str:
    """去掉设备序号、括号注释与空白，得到需求匹配用的核心品名。"""
    text = str(name or "")
    text = re.sub(r"[（(].*?[)）]", "", text)
    text = _SERIAL_RE.sub("", text)
    return re.sub(r"\s+", "", text).strip("-—_·")


def parse_carry_equipment(carry: str) -> list[dict[str, Any]]:
    """把调度指令 ``携带装备`` 文本解析成需求行，如 ``消防水泵1套、对讲机×2``。"""
    requirements: list[dict[str, Any]] = []
    for index, token in enumerate(_QTY_SPLIT_RE.split(str(carry or "")), start=1):
        token = token.strip()
        if not token:
            continue
        match = _QTY_TOKEN_RE.match(token)
        if not match:
            continue
        name = match.group("name") or token
        name = re.sub(r"\s+", "", name).strip()
        if not name:
            continue
        qty = int(match.group("qty") or 1)
        requirements.append(
            {
                "requirement_id": f"RQ-PARSE-{index}",
                "name": name,
                "type": normalize_item_name(name),
                "qty": qty,
                "unit": match.group("unit") or "件",
            }
        )
    return requirements


class EquipmentPackagingService(BaseModuleService):
    MODULE = MODULE
    ENTITY = "装备分装批次"
    OPERATION_TERM = "批次分装"
    LIST_FIELDS = ["title", "status", "fire_contexts", "actors"]
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER = ["场景初始态", "进行中", "已完成"]
    ACTION_RULES: dict[str, str] = {}

    # ------------------------------------------------------------------ 读取
    def _row(self) -> dict[str, Any]:
        rows = store.rows(self.MODULE)
        if not rows:
            row = fresh_packaging_state()
            rows.append(row)
            return row
        return rows[0]

    def catalog(self) -> list[dict[str, Any]]:
        """调度单候选目录：以 dispatch_order 模块记录为准，叠加场景注解。"""
        state = self._row()
        annotations = {
            str(item.get("module_id")): item
            for item in state.get("dispatch_annotations", [])
        }
        catalog: list[dict[str, Any]] = []
        for order in store.rows("dispatch_order"):
            order_id = order.get("id")
            fire_raw = str(order.get("关联火情", "") or "")
            ann = annotations.get(str(order_id), {})
            requirements = order.get("_equip_requirements")
            if not isinstance(requirements, list) or not requirements:
                requirements = parse_carry_equipment(str(order.get("携带装备", "") or ""))
            catalog.append(
                {
                    "id": order_id,
                    "dispatch_no": ann.get("dispatch_no") or f"DO-{order_id}",
                    "fire_id": ann.get("fire_id") or fire_key_of(fire_raw),
                    "fire_key": fire_key_of(fire_raw),
                    "fire_name": fire_raw,
                    "team_id": ann.get("team_id") or str(order.get("调度队伍", "")),
                    "team_name": str(order.get("调度队伍", "") or ""),
                    "segment": ann.get("segment", ""),
                    "status": order.get("status", ""),
                    "headcount": order.get("调度人数", ""),
                    "carry": order.get("携带装备", ""),
                    "commander": order.get("指挥长", ""),
                    "depart_time": order.get("出发时间", ""),
                    "remark": order.get("备注说明", ""),
                    "requirements": requirements,
                }
            )
        return catalog

    def snapshot(self) -> dict[str, Any]:
        """前端/测试主读模型：聚合文档 + 调度单候选目录。"""
        data = dict(self._row())
        data["dispatch_catalog"] = self.catalog()
        return data

    def state(self) -> dict[str, Any]:
        return self.snapshot()

    def list_batches(self) -> list[dict[str, Any]]:
        return list(self._row().get("batches", []))

    def get_batch(self, batch_id: str) -> dict[str, Any] | None:
        return next((b for b in self._row().get("batches", []) if b["batch_id"] == batch_id), None)

    def list_manifests(self, *, team: str | None = None, dispatch_id: Any = None,
                       batch_id: str | None = None) -> list[dict[str, Any]]:
        result = list(self._row().get("manifests", []))
        if team:
            needle = str(team).strip()
            result = [m for m in result if needle in (m.get("team_id", "") + m.get("team_name", ""))]
        if dispatch_id is not None:
            ref = self._resolve_dispatch_ref(dispatch_id)
            result = [m for m in result if self._dispatch_match(m, ref)]
        if batch_id:
            result = [m for m in result if m.get("batch_id") == batch_id]
        return result

    def get_manifest(self, manifest_id: str) -> dict[str, Any] | None:
        return next((m for m in self._row().get("manifests", [])
                     if m["manifest_id"] == manifest_id), None)

    def list_receipts(self, *, team: str | None = None, equipment_no: str | None = None) -> list[dict[str, Any]]:
        result = list(self._row().get("receipts", []))
        if team:
            needle = str(team).strip()
            result = [r for r in result if needle in (r.get("team_id", "") + r.get("team_name", "") + str(r.get("receiver", "")))]
        if equipment_no:
            needle = str(equipment_no).strip()
            result = [r for r in result if any(needle in str(it.get("equipment_no", "")) for it in r.get("items", []))]
        return result

    def list_units(self) -> list[dict[str, Any]]:
        return list(self._row().get("units", []))

    def register_unit(self, payload: dict[str, Any]) -> dict[str, Any]:
        """登记一件带唯一设备号的实物装备（如水泵序号），供分装占用与签收。"""
        equipment_no = str(pick_field(payload, "equipment_no", "equipmentNo", "设备号", "serial",
                                      default="") or "").strip()
        if not equipment_no:
            return self._fail("登记装备必须提供设备号（equipment_no）")
        name = str(pick_field(payload, "name", "装备名称", default=equipment_no) or equipment_no).strip()
        unit_type = str(pick_field(payload, "type", "装备类型", default="消防水泵") or "消防水泵").strip()
        qualified = payload.get("qualified", True)
        qualified = qualified is not False and str(qualified).lower() not in {"false", "0", "不合格", "否"}

        def work(state: dict[str, Any]) -> dict[str, Any]:
            if self._find_unit(state, equipment_no) is not None:
                raise PackagingError(f"设备号 {equipment_no} 已在实物台账中，不能重复登记")
            unit = {
                "equipment_no": equipment_no,
                "name": name,
                "type": unit_type,
                "batch_no": str(pick_field(payload, "batch_no", "批检批次", default="") or ""),
                "inspection_result": str(pick_field(payload, "inspection_result", "检验结论",
                                                    default="批检合格" if qualified else "批检不合格") or ""),
                "qualified": bool(qualified),
                "location": str(pick_field(payload, "location", "存放地点", default="物资库") or "物资库"),
                "status": "在库可用" if qualified else "失效",
                "fire_id": str(pick_field(payload, "fire_id", "关联火情", default="") or ""),
                "team_id": None,
                "holder": None,
                "active_manifest_id": None,
                "receipt_id": None,
                "note": str(pick_field(payload, "note", "备注", default="") or ""),
            }
            state.setdefault("units", []).append(unit)
            self._event(state, "unit_registered",
                        str(pick_field(payload, "operator", "actor", "经办人", default="库管") or "库管"),
                        f"登记实物设备 {equipment_no}（{name}，{unit['status']}）", equipment_no)
            return self._ok(f"设备 {equipment_no} 已登记入实物台账", unit=unit)

        return self._mutate(work)

    def list_inspections(self) -> list[dict[str, Any]]:
        return list(self._row().get("inspections", []))

    def list_requisitions(self) -> list[dict[str, Any]]:
        return list(self._row().get("requisitions", []))

    def get_requisition(self, requisition_id: str) -> dict[str, Any] | None:
        return next((r for r in self._row().get("requisitions", [])
                     if r["requisition_id"] == requisition_id), None)

    def get_application(self, application_id: str) -> dict[str, Any] | None:
        return next((a for a in self._row().get("applications", [])
                     if a["application_id"] == application_id), None)

    def list_events(self, limit: int = 200) -> list[dict[str, Any]]:
        return list(self._row().get("events", [])[-limit:])

    # ------------------------------------------------------------- 引用解析
    def _resolve_dispatch_ref(self, ref: Any) -> dict[str, Any]:
        """把请求里的调度单引用（模块 id / 单号 / 队伍+段落）解析成目录项。"""
        catalog = self.catalog()
        if isinstance(ref, int) or (isinstance(ref, str) and ref.isdigit()):
            target = int(ref)
            for item in catalog:
                if item["id"] == target:
                    return item
        text = str(ref or "").strip()
        for item in catalog:
            if text in {str(item["id"]), item["dispatch_no"], item["fire_id"]}:
                return item
        for item in catalog:
            if text and (text in item["dispatch_no"] or text in item["team_name"]
                         or text in item.get("segment", "") or text in item["fire_name"]):
                return item
        raise PackagingError(f"调度指令 {ref} 不存在或未登记")

    @staticmethod
    def _dispatch_match(manifest: dict[str, Any], ref: dict[str, Any]) -> bool:
        return manifest.get("dispatch_id") == ref["id"] or manifest.get("dispatch_no") == ref["dispatch_no"]

    def _resolve_dispatch_in_state(self, state: dict[str, Any], ref: Any) -> dict[str, Any]:
        catalog = self._catalog_from_state(state)
        if isinstance(ref, int) or (isinstance(ref, str) and str(ref).isdigit()):
            target = int(ref)
            for item in catalog:
                if item["id"] == target:
                    return item
        text = str(ref or "").strip()
        for item in catalog:
            if text in {str(item["id"]), item["dispatch_no"]}:
                return item
        for item in catalog:
            if text and (text in item["dispatch_no"] or text in item["team_name"]
                         or text in item.get("segment", "")):
                return item
        raise PackagingError(f"调度指令 {ref} 不存在或未登记")

    def _catalog_from_state(self, state: dict[str, Any]) -> list[dict[str, Any]]:
        annotations = {
            str(item.get("module_id")): item for item in state.get("dispatch_annotations", [])
        }
        catalog: list[dict[str, Any]] = []
        for order in store.rows("dispatch_order"):
            order_id = order.get("id")
            fire_raw = str(order.get("关联火情", "") or "")
            ann = annotations.get(str(order_id), {})
            requirements = order.get("_equip_requirements")
            if not isinstance(requirements, list) or not requirements:
                requirements = parse_carry_equipment(str(order.get("携带装备", "") or ""))
            catalog.append(
                {
                    "id": order_id,
                    "dispatch_no": ann.get("dispatch_no") or f"DO-{order_id}",
                    "fire_id": ann.get("fire_id") or fire_key_of(fire_raw),
                    "fire_key": fire_key_of(fire_raw),
                    "fire_name": fire_raw,
                    "team_id": ann.get("team_id") or str(order.get("调度队伍", "")),
                    "team_name": str(order.get("调度队伍", "") or ""),
                    "segment": ann.get("segment", ""),
                    "requirements": requirements,
                    "carry": order.get("携带装备", ""),
                }
            )
        return catalog

    # ------------------------------------------------------------- 事务骨架
    def _mutate(self, work: Callable[[dict[str, Any]], dict[str, Any]]) -> dict[str, Any]:
        try:
            with store.edit(self.MODULE):
                state = store.rows(self.MODULE)[0]
                return work(state)
        except PackagingError as exc:
            return {"ok": False, "message": str(exc)}

    def _event(self, state: dict[str, Any], kind: str, actor: str, message: str,
               ref: str | None = None) -> None:
        counters = state.setdefault("counters", {})
        seq = int(counters.get("event", len(state.get("events", [])))) + 1
        counters["event"] = seq
        state.setdefault("events", []).append(
            {"event_id": f"EV-NEW-{seq:04d}", "at": now_text(), "type": kind,
             "actor": actor or "系统", "ref": ref, "message": message}
        )

    @staticmethod
    def _fail(message: str, **extra: Any) -> dict[str, Any]:
        return {"ok": False, "message": message, **extra}

    @staticmethod
    def _ok(message: str, **extra: Any) -> dict[str, Any]:
        return {"ok": True, "message": message, **extra}

    # ------------------------------------------------------------- 设备占用
    def _occupying_line(self, state: dict[str, Any], equipment_no: str,
                        exclude_manifest: str | None = None) -> tuple[dict[str, Any], dict[str, Any]] | None:
        """返回该设备号当前占用它的（清单, 行）；失效/取消行不算有效占用。"""
        for manifest in state.get("manifests", []):
            if exclude_manifest and manifest["manifest_id"] == exclude_manifest:
                continue
            for line in manifest.get("lines", []):
                if line.get("equipment_no") == equipment_no and line.get("status") not in VOID_LINE_STATUSES:
                    return manifest, line
        return None

    def _find_unit(self, state: dict[str, Any], equipment_no: str) -> dict[str, Any] | None:
        return next((u for u in state.get("units", []) if u["equipment_no"] == equipment_no), None)

    def _assert_unit_allocatable(self, state: dict[str, Any], equipment_no: str,
                                  exclude_manifest: str | None = None) -> dict[str, Any]:
        unit = self._find_unit(state, equipment_no)
        if unit is None:
            raise PackagingError(f"设备号 {equipment_no} 不在装备实物台账中，无法分装")
        if unit.get("qualified") is False or unit.get("status") == "失效":
            raise PackagingError(f"设备号 {equipment_no} 已被批检回执判定失效，不能分装发放")
        occupant = self._occupying_line(state, equipment_no, exclude_manifest)
        if occupant is not None:
            manifest, line = occupant
            raise PackagingError(
                f"同一设备号 {equipment_no} 不能同时处于两支队可签收的有效分装清单："
                f"它已在清单 {manifest['manifest_no']}（{manifest.get('team_name')}，"
                f"行状态 {line.get('status')}）中占用"
            )
        return unit

    def _auto_allocate(self, state: dict[str, Any], requirement: dict[str, Any]) -> dict[str, Any] | None:
        """按需求品名/类型在库中找一台合格、未被占用的同类设备。"""
        core = normalize_item_name(requirement.get("type") or requirement.get("name") or "")
        name_core = normalize_item_name(requirement.get("name") or "")
        for unit in state.get("units", []):
            if unit.get("qualified") is not True or unit.get("status") != "在库可用":
                continue
            if self._occupying_line(state, unit["equipment_no"]):
                continue
            unit_core = normalize_item_name(unit.get("type") or "") + normalize_item_name(unit.get("name") or "")
            if core and (core in unit_core or unit_core in core):
                return unit
            if name_core and name_core in normalize_item_name(unit.get("name") or ""):
                return unit
        return None

    @staticmethod
    def _refresh_manifest_status(manifest: dict[str, Any]) -> None:
        statuses = [line.get("status") for line in manifest.get("lines", [])]
        if all(s == "已签收" for s in statuses):
            manifest["status"] = "已签齐"
        elif any(s in VOID_LINE_STATUSES for s in statuses) and any(s == "已签收" for s in statuses):
            manifest["status"] = "有失效-部分签收"
        elif any(s in VOID_LINE_STATUSES for s in statuses):
            manifest["status"] = "有失效-待补"
        elif any(s == "已签收" for s in statuses):
            manifest["status"] = "部分签收"
        elif all(s in {"待配发", "待签收", "已分配"} for s in statuses):
            manifest["status"] = "待签收"
        else:
            manifest["status"] = "进行中"

    # ------------------------------------------------------------- 建批次
    def create_batch(self, payload: dict[str, Any]) -> dict[str, Any]:
        dispatch_refs = (pick_field(payload, "dispatch_ids", "dispatch_order_ids",
                                    "order_ids", "dispatch_refs", "ids", default=[]) or [])
        if isinstance(dispatch_refs, (str, int)):
            dispatch_refs = [dispatch_refs]
        operator = str(pick_field(payload, "operator", "actor", "经办人", default="库管") or "库管").strip()
        batch_name = str(pick_field(payload, "name", "batch_name", "批次名称", default="") or "").strip()
        note = str(pick_field(payload, "note", "remark", "备注", default="") or "").strip()
        allocations = payload.get("allocations") or payload.get("items") or []
        alloc_map: dict[tuple[str, str], dict[str, Any]] = {}
        for alloc in allocations:
            if not isinstance(alloc, dict):
                continue
            key = (str(alloc.get("dispatch_id")), str(alloc.get("requirement_id")))
            alloc_map[key] = alloc

        def work(state: dict[str, Any]) -> dict[str, Any]:
            catalog = self._catalog_from_state(state)
            if not dispatch_refs:
                raise PackagingError("请至少勾选一条调度指令再创建分装批次")
            selected: list[dict[str, Any]] = []
            seen: set[Any] = set()
            for ref in dispatch_refs:
                item = self._resolve_dispatch_in_state(state, ref)
                if item["id"] in seen:
                    continue
                seen.add(item["id"])
                selected.append(item)
            if not selected:
                raise PackagingError("所选调度指令均无效")

            # 硬规则：一次分装只包含本火情上选择的调度指令。
            fire_keys = {item["fire_key"] for item in selected}
            if len(fire_keys) > 1:
                detail = "；".join(
                    f"{item['dispatch_no']}→{item['fire_id']}（{item['fire_name']}）"
                    for item in selected
                )
                raise PackagingError(
                    "一次分装只包含本火情上选择的调度指令，不能跨火情混装"
                    f"（哪怕是同一支队伍在别的火点的调度单）。所选指令火情不一致：{detail}"
                )
            fire_id = selected[0]["fire_id"]
            fire_name = selected[0]["fire_name"]

            counters = state.setdefault("counters", {})
            batch_seq = int(counters.get("batch_seq", len(state.get("batches", [])))) + 1
            counters["batch_seq"] = batch_seq
            ts = now_text()
            batch_id = f"BZ-NEW-{batch_seq:03d}"
            batch_no = f"FZ-{datetime.now():%Y%m%d}-{batch_seq:03d}"
            batch = {
                "batch_id": batch_id,
                "batch_no": batch_no,
                "name": batch_name or f"多选调度单分装批次（{fire_id}）",
                "fire_id": fire_id,
                "fire_name": fire_name,
                "dispatch_ids": [item["id"] for item in selected],
                "operator": operator,
                "created_at": ts,
                "status": "待签收",
                "note": note or f"多选 {len(selected)} 条同火情调度指令一次分装",
                "manifest_ids": [],
            }

            # 先完成全部计划与占用校验，再落库，保证失败时不留半成品。
            planned_manifests: list[dict[str, Any]] = []
            unit_updates: list[tuple[dict[str, Any], str, str]] = []
            for item in selected:
                team_id = item["team_id"]
                team_name = item["team_name"]
                manifest_id = f"MF-{batch_seq:03d}-D{item['id']}"
                manifest_no = f"QD-{batch_no[-3:]}-D{item['id']}"
                manifest = {
                    "manifest_id": manifest_id,
                    "manifest_no": manifest_no,
                    "batch_id": batch_id,
                    "dispatch_id": item["id"],
                    "dispatch_no": item["dispatch_no"],
                    "fire_id": fire_id,
                    "team_id": team_id,
                    "team_name": team_name,
                    "segment": item.get("segment", ""),
                    "status": "待签收",
                    "created_at": ts,
                    "signer": None,
                    "receiver": None,
                    "signed_at": None,
                    "receipt_id": None,
                    "lines": [],
                }
                for idx, req in enumerate(item.get("requirements", []), start=1):
                    rid = req.get("requirement_id") or f"RQ-D{item['id']}-{idx}"
                    alloc = alloc_map.get((str(item["id"]), str(rid)))
                    explicit_no = (alloc or {}).get("equipment_no")
                    unit = None
                    if explicit_no:
                        unit = self._assert_unit_allocatable(state, str(explicit_no), manifest_id)
                    else:
                        unit = self._auto_allocate(state, req)
                    line = {
                        "line_id": f"LN-{batch_seq:03d}-D{item['id']}-{idx}",
                        "requirement_id": rid,
                        "name": req.get("name", ""),
                        "type": req.get("type", req.get("name", "")),
                        "qty": int(req.get("qty") or 1),
                        "unit": req.get("unit", "件"),
                        "equipment_no": unit["equipment_no"] if unit else None,
                        "equipment_name": unit["name"] if unit else None,
                        "status": "待签收" if unit else "待配发",
                        "receiver": None,
                        "signed_at": None,
                        "receipt_id": None,
                    }
                    manifest["lines"].append(line)
                    if unit is not None:
                        unit_updates.append((unit, manifest_id, line["line_id"]))
                planned_manifests.append(manifest)
                batch["manifest_ids"].append(manifest_id)

            # 应用变更。
            state.setdefault("batches", []).append(batch)
            state.setdefault("manifests", []).extend(planned_manifests)
            for unit, manifest_id, _line_id in unit_updates:
                unit["status"] = "已分配"
                unit["active_manifest_id"] = manifest_id
            self._event(
                state, "batch_created", operator,
                f"创建分装批次 {batch_no}：勾选 {len(selected)} 条 {fire_id} 火情调度指令 "
                f"（{'、'.join(item['dispatch_no'] for item in selected)}），"
                f"生成 {len(planned_manifests)} 张分装签领清单",
                batch_id,
            )
            return self._ok(
                f"分装批次 {batch_no} 已创建，含 {len(planned_manifests)} 张各队分装签领清单，"
                "可由各队按自己的出发指令签领核对",
                batch=batch,
                manifests=planned_manifests,
            )

        return self._mutate(work)

    # ------------------------------------------------------------- 签收
    def sign_manifest(self, manifest_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        receiver = str(pick_field(payload, "receiver", "signer", "签收人", "领取人", default="") or "").strip()
        operator = str(pick_field(payload, "operator", "actor", "经办人", default=receiver or "领取人") or receiver or "领取人").strip()
        note = str(pick_field(payload, "note", "remark", "备注", default="") or "").strip()
        line_ids = payload.get("line_ids") or payload.get("lineIds")
        target_ids = {str(x) for x in line_ids} if isinstance(line_ids, list) and line_ids else None
        if not receiver:
            return self._fail("签收必须填写领取人")

        def work(state: dict[str, Any]) -> dict[str, Any]:
            manifest = self.get_manifest(manifest_id)
            if manifest is None or manifest["manifest_id"] != manifest_id:
                manifest = next((m for m in state.get("manifests", [])
                                 if m["manifest_id"] == manifest_id), None)
            if manifest is None:
                raise PackagingError(f"分装签领清单 {manifest_id} 不存在")
            targets = [
                line for line in manifest.get("lines", [])
                if line.get("status") in SIGNABLE_STATUSES
                and (target_ids is None or line["line_id"] in target_ids)
            ]
            existing_receipt = next(
                (r for r in state.get("receipts", []) if r.get("manifest_id") == manifest_id),
                None,
            )
            if not targets:
                if existing_receipt is not None:
                    return self._ok(
                        f"清单 {manifest['manifest_no']} 已由 {existing_receipt.get('receiver')} 签收，"
                        "重复提交不重复出具凭条（收货凭条保持唯一）",
                        duplicated=True, receipt=existing_receipt, manifest=manifest,
                    )
                raise PackagingError(f"清单 {manifest['manifest_no']} 没有待签收的明细行")

            ts = now_text()
            new_items: list[dict[str, Any]] = []
            # 一张清单对应一张凭条：新凭条 id 由清单 id 确定性派生，先于行更新算出，
            # 以便同步回写设备台账的 receipt_id；重复提交在上方幂等返回。
            receipt_id = existing_receipt["receipt_id"] if existing_receipt else f"RCPT-{manifest_id.replace('MF-', '')}"
            for line in targets:
                equipment_no = line.get("equipment_no")
                if equipment_no:
                    unit = self._find_unit(state, str(equipment_no))
                    if unit is not None and (unit.get("qualified") is False or unit.get("status") == "失效"):
                        raise PackagingError(
                            f"设备号 {equipment_no} 已失效（批检回执确认），不能签收；请走补领流程")
                    occupant = self._occupying_line(state, str(equipment_no), manifest_id)
                    if occupant is not None:
                        other_mf, other_line = occupant
                        raise PackagingError(
                            f"设备号 {equipment_no} 已在另一支队的有效清单 "
                            f"{other_mf['manifest_no']}（{other_mf.get('team_name')}）中，"
                            "同一设备号不能同时供两支队签收")
                line["status"] = "已签收"
                line["receiver"] = receiver
                line["signed_at"] = ts
                line["sign_operator"] = operator
                new_items.append({
                    "line_id": line["line_id"],
                    "requirement_id": line.get("requirement_id"),
                    "equipment_no": equipment_no,
                    "name": line.get("equipment_name") or line.get("name"),
                    "qty": line.get("qty", 1),
                    "receiver": receiver,
                })
                if equipment_no:
                    unit = self._find_unit(state, str(equipment_no))
                    if unit is not None:
                        unit["status"] = "已签收"
                        unit["team_id"] = manifest.get("team_id")
                        unit["holder"] = receiver
                        unit["active_manifest_id"] = manifest_id
                        unit["receipt_id"] = receipt_id

            # 一张清单对应一张分装凭条：首次签收建条，后续行追加入同条；
            # 已存在的 immutable 原凭条不会被改写（其历史 items 原样保留）。
            if existing_receipt is None:
                receipt = {
                    "receipt_id": receipt_id,
                    "receipt_no": f"PZ-{manifest['manifest_no']}",
                    "kind": "分装签领凭条",
                    "batch_id": manifest.get("batch_id"),
                    "manifest_id": manifest_id,
                    "dispatch_id": manifest.get("dispatch_id"),
                    "dispatch_no": manifest.get("dispatch_no"),
                    "fire_id": manifest.get("fire_id"),
                    "team_id": manifest.get("team_id"),
                    "team_name": manifest.get("team_name"),
                    "segment": manifest.get("segment", ""),
                    "receiver": receiver,
                    "operator": operator,
                    "signed_at": ts,
                    "immutable": False,
                    "items": new_items,
                    "note": note or f"{manifest.get('team_name')} 依据出发指令 {manifest.get('dispatch_no')} 的分装签领清单签收",
                }
                state.setdefault("receipts", []).append(receipt)
                manifest["receipt_id"] = receipt_id
            else:
                receipt = existing_receipt
                receipt["items"].extend(new_items)
                receipt["signed_at"] = ts
                if not receipt.get("receiver"):
                    receipt["receiver"] = receiver
                if note:
                    receipt["note"] = (receipt.get("note", "") + "；" + note).strip("；")

            manifest["signer"] = manifest.get("signer") or receiver
            manifest["receiver"] = receiver
            manifest["signed_at"] = ts
            self._refresh_manifest_status(manifest)
            if manifest["status"] == "已签齐":
                manifest["status"] = "已签齐"
            self._event(
                state, "receipt_signed", receiver,
                f"{manifest.get('team_name')} 签收清单 {manifest['manifest_no']}："
                f"{'、'.join(str(it.get('equipment_no') or it.get('name')) for it in new_items)}"
                f"（领取人 {receiver}，凭条 {receipt['receipt_id']}）",
                receipt["receipt_id"],
            )
            return self._ok(
                f"签收成功：{len(new_items)} 条明细已由 {receiver} 签领，凭条 {receipt['receipt_id']} 已归档；"
                "重复提交不会产生第二份收货",
                receipt=receipt, manifest=manifest, new_items=new_items,
            )

        return self._mutate(work)

    # ------------------------------------------------------------- 批检回执
    def confirm_inspection(self, inspection_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        operator = str(pick_field(payload, "operator", "actor", "经办人", default="吴库安") or "吴库安").strip()
        note = str(pick_field(payload, "note", "remark", "备注", default="") or "").strip()

        def work(state: dict[str, Any]) -> dict[str, Any]:
            inspection = next((x for x in state.get("inspections", [])
                               if x["inspection_id"] == inspection_id), None)
            if inspection is None:
                raise PackagingError(f"批检回执 {inspection_id} 不存在")
            if inspection.get("status") == "已确认":
                return self._ok(
                    f"批检回执 {inspection_id} 已确认过：失效泵行与首次回包挂起状态保持一致，不重复处理",
                    duplicated=True, inspection=inspection,
                )
            ts = now_text()
            inspection["status"] = "已确认"
            inspection["confirm_operator"] = operator
            inspection["confirmed_at"] = ts
            if note:
                inspection["note"] = inspection.get("note", "") + "；确认备注：" + note

            affected_lines: list[dict[str, Any]] = []
            for equipment_no in inspection.get("equipment_nos", []):
                unit = self._find_unit(state, equipment_no)
                if unit is not None:
                    unit["qualified"] = False
                    unit["status"] = "失效"
                    unit["invalid_reason"] = f"批检回执 {inspection_id}（{inspection.get('receipt_no')}）确认批次 {inspection.get('batch_no')} 不合格"
                for manifest in state.get("manifests", []):
                    for line in manifest.get("lines", []):
                        if line.get("equipment_no") == equipment_no and line.get("status") not in VOID_LINE_STATUSES:
                            line["status"] = "失效"
                            line["reason"] = (
                                f"迟到批检回执 {inspection_id} 确认 {inspection.get('batch_no')} 批次不合格："
                                f"{inspection.get('conclusion', '')}"
                            )
                            line["inspection_id"] = inspection_id
                            affected_lines.append({"manifest_id": manifest["manifest_id"],
                                                   "manifest_no": manifest["manifest_no"],
                                                   "line_id": line["line_id"],
                                                   "equipment_no": equipment_no})
                    self._refresh_manifest_status(manifest)

            # 挂起共同申请的首次回包。
            suspended_callback = None
            app = next((a for a in state.get("applications", [])
                        if a["application_id"] == inspection.get("application_id")), None)
            if app is not None:
                for callback in state.get("callbacks", []):
                    if callback.get("application_id") != app["application_id"]:
                        continue
                    is_first = callback.get("seq") == 1 or callback.get("kind") == "首次回包"
                    if is_first and callback.get("status") not in {"已挂起", "已回包"}:
                        callback["status"] = "已挂起"
                        callback["suspended_at"] = ts
                        callback["suspend_operator"] = operator
                        callback["reason"] = (
                            f"南队水泵批次 {inspection.get('batch_no')} 经迟到批检回执确认失效"
                            f"（{inspection_id}），共同试水前提不成立，首次回包挂起"
                        )
                        suspended_callback = callback
                for task in app.get("tasks", []):
                    if task.get("code") == "JOINT_WATER_TEST" and task.get("status") not in DONE_TASK_STATUSES:
                        task["status"] = "条件不足-挂起"
                        task["blocked_reason"] = "南队尚无合格水泵（WP-002 批检失效）"
                req = next((r for r in state.get("requisitions", [])
                            if r["requisition_id"] == inspection.get("requisition_id")), None)
                if req is not None and req.get("status") not in {"已办结", "已重新打开-待南队签领"}:
                    req["status"] = "批次失效-待重新打开"

            self._event(
                state, "inspection_confirmed", operator,
                f"确认批检回执 {inspection_id}：{'、'.join(inspection.get('equipment_nos', []))} 判定失效，"
                f"影响清单行 {len(affected_lines)} 条；"
                + ("共同申请首次回包已挂起" if suspended_callback else "首次回包无需挂起（状态已一致）"),
                inspection_id,
            )
            return self._ok(
                f"批检回执 {inspection_id} 已确认：南队泵 {'、'.join(inspection.get('equipment_nos', []))} 失效，"
                "共同申请首次回包已挂起，待补合格水泵",
                inspection=inspection, affected_lines=affected_lines,
                suspended_callback=suspended_callback,
            )

        return self._mutate(work)

    def suspend_first_callback(self, application_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        operator = str(pick_field(payload, "operator", "actor", "经办人", default="沈指挥") or "沈指挥").strip()
        reason = str(pick_field(payload, "reason", "挂起原因", default="南队水泵批次失效，共同试水条件不满足")
                     or "南队水泵批次失效，共同试水条件不满足").strip()

        def work(state: dict[str, Any]) -> dict[str, Any]:
            app = next((a for a in state.get("applications", [])
                        if a["application_id"] == application_id), None)
            if app is None:
                raise PackagingError(f"出发申请 {application_id} 不存在")
            callback = next((c for c in state.get("callbacks", [])
                             if c.get("application_id") == application_id
                             and (c.get("seq") == 1 or c.get("kind") == "首次回包")), None)
            if callback is None:
                raise PackagingError(f"申请 {application_id} 没有首次回包")
            if callback["status"] == "已挂起":
                return self._ok("首次回包本就处于挂起状态，操作幂等", duplicated=True, callback=callback)
            if callback["status"] == "已回包":
                raise PackagingError("首次回包已经发出，不能再挂起")
            ts = now_text()
            callback["status"] = "已挂起"
            callback["suspended_at"] = ts
            callback["suspend_operator"] = operator
            callback["reason"] = reason
            self._event(state, "callback_suspended", operator,
                        f"挂起申请 {application_id} 的首次回包 {callback['callback_id']}：{reason}",
                        callback["callback_id"])
            return self._ok(f"共同申请首次回包 {callback['callback_id']} 已挂起", callback=callback)

        return self._mutate(work)

    # ------------------------------------------------------------- 北段独立任务
    def complete_task(self, task_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        operator = str(pick_field(payload, "operator", "actor", "经办人", default="") or "").strip()
        result = str(pick_field(payload, "result", "交付结果", "检查结果", default="") or "").strip()
        note = str(pick_field(payload, "note", "remark", "备注", default="") or "").strip()

        def work(state: dict[str, Any]) -> dict[str, Any]:
            target_app = None
            task = None
            for app in state.get("applications", []):
                for item in app.get("tasks", []):
                    if item["task_id"] == task_id:
                        target_app, task = app, item
                        break
                if task is not None:
                    break
            if task is None:
                raise PackagingError(f"任务 {task_id} 不存在")
            if task.get("status") in DONE_TASK_STATUSES:
                return self._ok(
                    f"任务 {task['title']} 已由 {task.get('operator') or task.get('handler')} 交回，重复提交不重复处理",
                    duplicated=True, task=task, application=target_app,
                )
            handler = task.get("handler") or "原经办人"
            actor = operator or handler
            ts = now_text()
            task["status"] = "已交回" if task.get("code") == "NORTH_SEGMENT_CHECK" else "已完成"
            task["operator"] = actor
            task["completed_at"] = ts
            task["result"] = result or task.get("deliverable") or f"{task['title']}已完成并交回结果"
            if note:
                task["note"] = note
            self._event(
                state, "task_completed", actor,
                f"原经办人 {actor} 处理独立任务「{task['title']}」并交回该段结果：{task['result'][:80]}",
                task["task_id"],
            )
            return self._ok(
                f"「{task['title']}」已由原经办人 {actor} 独立处理并交回结果；"
                "该操作不依赖南队补泵，与补件线互不阻断",
                task=task, application=target_app,
            )

        return self._mutate(work)

    def confirm_north_check(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = dict(payload or {})
        payload.setdefault("task_id", "TASK-DP-N-CHECK")
        return self.complete_task("TASK-DP-N-CHECK", payload)

    # ------------------------------------------------------------- 重新打开领用请求
    def reopen_requisition(self, requisition_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        operator = str(pick_field(payload, "operator", "actor", "经办人", "库管", default="吴库安") or "吴库安").strip()
        equipment_no = str(pick_field(payload, "equipment_no", "equipmentNo", "spare_equipment_no",
                                      "设备号", default="WP-003") or "WP-003").strip()
        note = str(pick_field(payload, "note", "remark", "备注", default="") or "").strip()

        def work(state: dict[str, Any]) -> dict[str, Any]:
            req = next((r for r in state.get("requisitions", [])
                        if r["requisition_id"] == requisition_id), None)
            if req is None:
                raise PackagingError(f"领用请求 {requisition_id} 不存在")

            existing_mf = next((m for m in state.get("manifests", [])
                                if m.get("supplement_for_requisition") == requisition_id), None)
            if req.get("supplement_manifest_id") and existing_mf is None:
                existing_mf = self.get_manifest(req["supplement_manifest_id"])
            if existing_mf is not None:
                return self._ok(
                    f"原领用请求 {requisition_id} 已重新打开并生成补充分装清单 "
                    f"{existing_mf['manifest_no']}，备用泵待南队签领（不重复开单）",
                    duplicated=True, requisition=req, manifest=existing_mf,
                )
            if req.get("status") == "已办结":
                raise PackagingError(f"领用请求 {requisition_id} 已办结，不能重新打开")

            unit = self._assert_unit_allocatable(state, equipment_no)
            catalog = self._catalog_from_state(state)
            dispatch = self._resolve_dispatch_in_state(state, req.get("dispatch_id"))
            counters = state.setdefault("counters", {})
            batch_seq = int(counters.get("batch_seq", len(state.get("batches", [])))) + 1
            counters["batch_seq"] = batch_seq
            ts = now_text()
            batch_id = f"BZ-NEW-{batch_seq:03d}"
            batch_no = f"FZ-{datetime.now():%Y%m%d}-{batch_seq:03d}-BL"
            manifest_id = f"MF-DP-S-{batch_seq:03d}-BL" if req["requisition_id"] == "REQ-DP-S-001" \
                else f"MF-BL-{batch_seq:03d}"
            manifest_no = f"QD-BL-{batch_seq:03d}"
            requirement_id = req.get("requirement_id") or f"RQ-REQ-{requisition_id}"

            batch = {
                "batch_id": batch_id,
                "batch_no": batch_no,
                "name": f"补领分装批次（重新打开原领用请求 {req['requisition_no']}）",
                "fire_id": req.get("fire_id") or dispatch["fire_id"],
                "fire_name": dispatch["fire_name"],
                "dispatch_ids": [dispatch["id"]],
                "operator": operator,
                "created_at": ts,
                "status": "待签收",
                "note": "库管重新打开原领用请求后的补件分装，只含本火情该调度指令的待补项",
                "manifest_ids": [manifest_id],
                "linked_requisition_id": requisition_id,
            }
            manifest = {
                "manifest_id": manifest_id,
                "manifest_no": manifest_no,
                "batch_id": batch_id,
                "dispatch_id": dispatch["id"],
                "dispatch_no": dispatch["dispatch_no"],
                "fire_id": batch["fire_id"],
                "team_id": req.get("team_id") or dispatch["team_id"],
                "team_name": req.get("team_name") or dispatch["team_name"],
                "segment": dispatch.get("segment", ""),
                "status": "待签收",
                "created_at": ts,
                "signer": None,
                "receiver": None,
                "signed_at": None,
                "receipt_id": None,
                "supplement_for_requisition": requisition_id,
                "responsibility": {
                    "replenish_confirm_owner": f"{operator}（库管）",
                    "pickup_owner": req.get("pickup_owner") or f"{req.get('team_name')}领取人",
                },
                "lines": [
                    {
                        "line_id": f"LN-BL-{batch_seq:03d}-1",
                        "requirement_id": requirement_id,
                        "name": req.get("item_name", "消防水泵"),
                        "type": "消防水泵",
                        "qty": int(req.get("qty") or 1),
                        "unit": "台",
                        "equipment_no": equipment_no,
                        "equipment_name": unit["name"],
                        "status": "待签收",
                        "receiver": None,
                        "signed_at": None,
                        "receipt_id": None,
                        "reason": f"原泵 {req.get('original_equipment_no')} 批检失效，库管重新打开原请求改发备用泵",
                    }
                ],
            }
            unit["status"] = "已分配"
            unit["active_manifest_id"] = manifest_id
            state.setdefault("batches", []).append(batch)
            state.setdefault("manifests", []).append(manifest)

            req["status"] = "已重新打开-待南队签领"
            req["reopened_at"] = ts
            req["reopen_operator"] = operator
            req["replenish_confirm_operator"] = operator
            req["supplement_batch_id"] = batch_id
            req["supplement_manifest_id"] = manifest_id
            req["issued_equipment_no"] = equipment_no
            req["note"] = (req.get("note", "") + f"；{ts} 库管 {operator} 重新打开并确认补件，"
                           f"配发合格备用泵 {equipment_no}，待 {req.get('pickup_owner')} 签领").strip("；")
            self._event(
                state, "requisition_reopened", operator,
                f"库管 {operator} 从库房重新打开原领用请求 {req['requisition_no']}（补件确认责任：库管），"
                f"配发合格备用泵 {equipment_no}，生成补充分装清单 {manifest_no}，"
                f"明确待领责任：{req.get('pickup_owner')}",
                requisition_id,
            )
            return self._ok(
                f"库管 {operator} 已重新打开原领用请求 {req['requisition_no']} 并完成补件确认："
                f"备用泵 {equipment_no} 已锁入南队补充分装清单 {manifest_no}，"
                f"等待 {req.get('pickup_owner')} 签领",
                requisition=req, batch=batch, manifest=manifest,
                responsibility=manifest["responsibility"],
            )

        return self._mutate(work)

    # ------------------------------------------------------------- 共同试水闸门
    def pump_gate(self, state: dict[str, Any], app: dict[str, Any]) -> dict[str, Any]:
        """核对申请涉及的每支队伍是否都有「合格且已签收」的水泵。"""
        joint_task = next((t for t in app.get("tasks", []) if t.get("code") == "JOINT_WATER_TEST"), None)
        team_ids = (joint_task or {}).get("gate", {}).get("teams", [])
        teams = {t["team_id"]: t for t in state.get("teams", [])}
        gate_rows: list[dict[str, Any]] = []
        missing: list[str] = []
        for team_id in team_ids:
            team = teams.get(team_id, {})
            hit = None
            for manifest in state.get("manifests", []):
                if manifest.get("team_id") != team_id:
                    continue
                for line in manifest.get("lines", []):
                    if line.get("status") != "已签收":
                        continue
                    if "水泵" not in str(line.get("type", "")) and "水泵" not in str(line.get("name", "")):
                        continue
                    no = line.get("equipment_no")
                    unit = self._find_unit(state, str(no)) if no else None
                    if unit is not None and unit.get("qualified") is False:
                        continue
                    hit = {
                        "team_id": team_id,
                        "team_name": manifest.get("team_name") or team.get("name"),
                        "segment": manifest.get("segment") or team.get("segment", ""),
                        "equipment_no": no,
                        "equipment_name": line.get("equipment_name"),
                        "receiver": line.get("receiver"),
                        "receipt_id": line.get("receipt_id"),
                        "manifest_id": manifest["manifest_id"],
                    }
                    break
                if hit:
                    break
            if hit:
                gate_rows.append(hit)
            else:
                reason = f"{team.get('name', team_id)} 尚无合格水泵的有效签收记录"
                missing.append(reason)
                gate_rows.append({"team_id": team_id, "team_name": team.get("name", team_id),
                                  "ready": False, "reason": reason})
        ready = not missing and len(gate_rows) == len(team_ids)
        return {"ready": ready, "teams": gate_rows, "missing": missing}

    def run_joint_test(self, application_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        operator = str(pick_field(payload, "operator", "actor", "指挥", default="沈指挥") or "沈指挥").strip()
        result = str(pick_field(payload, "result", "试水结果", default="") or "").strip()
        note = str(pick_field(payload, "note", "remark", "备注", default="") or "").strip()

        def work(state: dict[str, Any]) -> dict[str, Any]:
            app = next((a for a in state.get("applications", [])
                        if a["application_id"] == application_id), None)
            if app is None:
                raise PackagingError(f"出发申请 {application_id} 不存在")
            joint = next((t for t in app.get("tasks", []) if t.get("code") == "JOINT_WATER_TEST"), None)
            if joint is None:
                raise PackagingError("申请中没有南北共同试水任务")
            if joint.get("status") in DONE_TASK_STATUSES and app.get("status") == "已确认":
                cb = next((c for c in state.get("callbacks", [])
                           if c.get("application_id") == application_id and c.get("seq") == 2), None)
                return self._ok("共同试水已办理且申请已确认，重复办理不重复出具回包",
                                duplicated=True, application=app, task=joint, callback=cb)
            gate = self.pump_gate(state, app)
            if not gate["ready"]:
                raise PackagingError(
                    "共同试水条件未满足，不能办理：" + "；".join(gate["missing"])
                    + "。请先由库管补件并让南队签领备用泵。"
                )
            ts = now_text()
            pump_desc = "、".join(f"{row['segment'] or row['team_name']} {row['equipment_no']}"
                                 for row in gate["teams"] if row.get("equipment_no"))
            joint["status"] = "已完成"
            joint["operator"] = operator
            joint["completed_at"] = ts
            joint["result"] = result or (
                f"南北共同试水合格：{pump_desc} 两台水泵启动、压力与流量达标，"
                "东坡逃生保障线南北段供水贯通"
            )
            if note:
                joint["note"] = note
            app["status"] = "已确认"
            app["confirmed_at"] = ts
            app["confirm_operator"] = operator

            counters = state.setdefault("counters", {})
            cb_seq = max([int(c.get("seq", 0)) for c in state.get("callbacks", [])
                          if c.get("application_id") == application_id] + [0]) + 1
            callback = {
                "callback_id": f"CB-DP-{cb_seq:03d}" if application_id == "APP-DP-JOINT-001"
                else f"CB-NEW-{counters.get('event', 0) + 1:04d}",
                "application_id": application_id,
                "seq": cb_seq,
                "title": "南北共同试水结果回包（补办）",
                "kind": "试水结果回包",
                "created_at": ts,
                "status": "已回包",
                "operator": operator,
                "result": joint["result"],
                "note": "首次回包 CB-DP-001 因南队批次失效保持挂起；本回包在备用泵签领、共同试水合格后出具",
            }
            state.setdefault("callbacks", []).append(callback)
            app.setdefault("callback_ids", []).append(callback["callback_id"])

            # 原领用请求随南队新收货闭环。
            req = next((r for r in state.get("requisitions", [])
                        if r.get("supplement_manifest_id")), None)
            if req is not None:
                supplement = self.get_manifest(req["supplement_manifest_id"])
                if supplement is not None and all(
                    line.get("status") == "已签收" for line in supplement.get("lines", [])
                ):
                    req["status"] = "已办结"
                    req["closed_at"] = ts

            self._event(
                state, "joint_test_done", operator,
                f"办理南北共同试水合格（{pump_desc}），出发申请 {app['application_no']} 确认办结，"
                f"出具回包 {callback['callback_id']}；首次回包仍按规定挂起保留",
                callback["callback_id"],
            )
            return self._ok(
                "南北共同试水已办理合格，出发申请已确认办结；北队原收货凭条与南队备用泵新收货凭条各一份",
                application=app, task=joint, gate=gate, callback=callback,
            )

        return self._mutate(work)

    # ------------------------------------------------------------- 核对/补领
    def coverage(self, dispatch_ref: Any) -> dict[str, Any]:
        state = self._row()
        item = self._resolve_dispatch_in_state(state, dispatch_ref)
        return self._coverage_for(state, item)

    def all_coverage(self) -> list[dict[str, Any]]:
        state = self._row()
        return [self._coverage_for(state, item) for item in self._catalog_from_state(state)]

    def _coverage_for(self, state: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
        manifests = [m for m in state.get("manifests", []) if self._dispatch_match(m, item)]
        requirement_rows: list[dict[str, Any]] = []
        missing: list[dict[str, Any]] = []
        for req in item.get("requirements", []):
            rid = req.get("requirement_id")
            qty = int(req.get("qty") or 1)
            matched_lines: list[dict[str, Any]] = []
            for mf in manifests:
                for line in mf.get("lines", []):
                    if rid and line.get("requirement_id") == rid:
                        matched_lines.append((mf, line))
                    elif not rid and normalize_item_name(line.get("name", "")) == normalize_item_name(req.get("name", "")):
                        matched_lines.append((mf, line))
            received = sum(int(line.get("qty", 1)) for _mf, line in matched_lines
                          if line.get("status") == "已签收")
            allocated = sum(int(line.get("qty", 1)) for _mf, line in matched_lines
                            if line.get("status") in SIGNABLE_STATUSES)
            failed = [{"manifest_no": mf["manifest_no"], "equipment_no": ln.get("equipment_no"),
                       "reason": ln.get("reason") or "批检失效"}
                      for mf, ln in matched_lines if ln.get("status") in VOID_LINE_STATUSES]
            shortage = max(0, qty - received)
            details: list[str] = []
            for mf, line in matched_lines:
                if line.get("status") == "已签收":
                    details.append(f"{mf['manifest_no']} 已签收 {line.get('equipment_no') or line.get('name')} ×{line.get('qty',1)}（领取人 {line.get('receiver')}）")
                elif line.get("status") in SIGNABLE_STATUSES:
                    details.append(f"{mf['manifest_no']} 已分装 {line.get('equipment_no') or line.get('name')}，待 {mf.get('receiver') or mf.get('team_name')} 签收")
                elif line.get("status") in VOID_LINE_STATUSES:
                    details.append(f"{mf['manifest_no']} {line.get('equipment_no') or line.get('name')} 已失效：{line.get('reason')}")
            if not matched_lines:
                details.append("尚未分装，无签领清单明细")
            row = {
                "requirement_id": rid,
                "name": req.get("name", ""),
                "type": req.get("type", req.get("name", "")),
                "required_qty": qty,
                "received_qty": min(received, qty) if received else 0,
                "allocated_qty": allocated,
                "shortage_qty": shortage,
                "status": "已领足" if shortage == 0 else ("待补" if shortage else "待签收"),
                "details": details,
                "failed_units": failed,
            }
            requirement_rows.append(row)
            if shortage > 0:
                missing.append({
                    "requirement_id": rid, "name": req.get("name", ""),
                    "shortage_qty": shortage,
                    "reason": "；".join(details) or "未发放",
                })
        complete = not missing
        return {
            "dispatch_id": item["id"],
            "dispatch_no": item["dispatch_no"],
            "fire_id": item["fire_id"],
            "fire_name": item["fire_name"],
            "team_id": item["team_id"],
            "team_name": item["team_name"],
            "segment": item.get("segment", ""),
            "complete": complete,
            "shortage_count": len(missing),
            "shortage_qty": sum(m["shortage_qty"] for m in missing),
            "manifest_ids": [m["manifest_id"] for m in manifests],
            "requirements": requirement_rows,
            "missing": missing,
            "can_reapply": not complete,
        }

    def verify_dispatch(self, dispatch_ref: Any, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        operator = str(pick_field(payload, "operator", "actor", "核对人", default="调度核对席") or "调度核对席").strip()

        def work(state: dict[str, Any]) -> dict[str, Any]:
            item = self._resolve_dispatch_in_state(state, dispatch_ref)
            report = self._coverage_for(state, item)
            counters = state.setdefault("counters", {})
            seq = int(counters.get("check", 0)) + 1
            counters["check"] = seq
            record = {
                "check_id": f"CHK-{seq:03d}",
                "at": now_text(),
                "operator": operator,
                "dispatch_id": item["id"],
                "dispatch_no": item["dispatch_no"],
                "complete": report["complete"],
                "shortage_count": report["shortage_count"],
                "missing": report["missing"],
                "consumed_manifest_ids": report["manifest_ids"],
            }
            state.setdefault("coverage_checks", []).append(record)
            self._event(
                state, "dispatch_checked", operator,
                f"调度指令 {item['dispatch_no']} 消费分装签领清单核对出发装备："
                + ("所需物品已领足" if report["complete"]
                   else f"发现待补明细 {report['shortage_count']} 项，可重新申请补领"),
                item["dispatch_no"],
            )
            return self._ok(
                "出发装备核对完成：已按分装签领清单逐项核销" + ("，装备领足" if report["complete"] else "，存在待补明细"),
                coverage=report, check=record,
            )

        return self._mutate(work)

    def reapply(self, dispatch_ref: Any, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        operator = str(pick_field(payload, "operator", "actor", "申请人", default="") or "").strip()
        reason = str(pick_field(payload, "reason", "note", "备注", default="") or "").strip()

        def work(state: dict[str, Any]) -> dict[str, Any]:
            item = self._resolve_dispatch_in_state(state, dispatch_ref)
            report = self._coverage_for(state, item)
            if report["complete"]:
                return self._ok(f"调度指令 {item['dispatch_no']} 的出发装备已领足，无需重新申请",
                                coverage=report, reapplied=False)
            # 已有未办结的领用请求则复用（南队场景即原 REQ-DP-S-001，由库管重新打开）。
            existing = next((r for r in state.get("requisitions", [])
                             if r.get("dispatch_id") == item["id"] and r.get("status") != "已办结"), None)
            ts = now_text()
            if existing is not None:
                self._event(
                    state, "reapply", operator or item["team_name"],
                    f"调度指令 {item['dispatch_no']} 提出补领核对：复用在途原领用请求 {existing['requisition_no']}"
                    f"（状态 {existing['status']}），待库管重新打开/补发",
                    existing["requisition_id"],
                )
                return self._ok(
                    f"待补明细已登记，复用原领用请求 {existing['requisition_no']}（当前状态：{existing['status']}）；"
                    "库管可在库房重新打开该请求并配发补件",
                    coverage=report, requisition=existing, reapplied=False,
                    shortage=report["missing"],
                )
            counters = state.setdefault("counters", {})
            seq = len(state.get("requisitions", [])) + 1
            req_id = f"REQ-NEW-{seq:03d}"
            req = {
                "requisition_id": req_id,
                "requisition_no": f"LY-REAPPLY-{datetime.now():%Y%m%d}-{seq:03d}",
                "title": f"{item['dispatch_no']} 出发装备补领申请",
                "dispatch_id": item["id"],
                "dispatch_no": item["dispatch_no"],
                "fire_id": item["fire_id"],
                "team_id": item["team_id"],
                "team_name": item["team_name"],
                "requirement_id": report["missing"][0]["requirement_id"] if report["missing"] else None,
                "item_name": "、".join(m["name"] for m in report["missing"]),
                "qty": sum(int(m["shortage_qty"]) for m in report["missing"]),
                "original_equipment_no": None,
                "requested_by": operator or item["team_name"],
                "created_at": ts,
                "status": "待库房处理",
                "confirm_owner": "库管（待指派补件确认人）",
                "pickup_owner": f"{item['team_name']}领取人",
                "replenish_confirm_operator": None,
                "reopened_at": None,
                "reopen_operator": None,
                "supplement_batch_id": None,
                "supplement_manifest_id": None,
                "shortage": report["missing"],
                "note": reason or "调度指令消费分装清单核对后发现未领足，重新申请补领",
            }
            state.setdefault("requisitions", []).append(req)
            self._event(
                state, "reapply_created", operator or item["team_name"],
                f"调度指令 {item['dispatch_no']} 重新申请补领 {req['item_name']}，"
                f"待补明细 {report['shortage_count']} 项，请求 {req['requisition_no']}",
                req_id,
            )
            return self._ok(f"已提交补领申请 {req['requisition_no']}，待补明细："
                            + "；".join(f"{m['name']}×{m['shortage_qty']}" for m in report["missing"]),
                            coverage=report, requisition=req, reapplied=True)

        return self._mutate(work)

    # ------------------------------------------------------------- 重置
    def reset_scenario(self) -> dict[str, Any]:
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            fresh = fresh_packaging_state()
            rows.clear()
            rows.append(fresh)
        return self._ok("东坡逃生保障线分装场景已重置为初始状态（WP-001 原凭条、待确认回执等均复原）",
                        state=self.snapshot())


# 单例，供路由与场景脚本直接使用。
packaging_service = EquipmentPackagingService()


def ensure_scenario_data() -> None:
    """把本特性依赖的场景调度单/装备档案补齐到已存在的数据库（幂等）。

    全新数据库由 ``Store`` 按 ``SEED_ROWS`` 直接播种；对升级前已生成的
    ``runtime/workbench.sqlite3``，这里按 id 补入新增的 4/5/6 号调度指令与
    4-7 号装备档案，并确保分装聚合文档存在。
    """
    for module in ("dispatch_order", "equipment_use"):
        with store.edit(module):
            rows = store.rows(module)
            existing_ids = {row.get("id") for row in rows}
            for seed_row in SEED_ROWS.get(module, []):
                if seed_row.get("id") not in existing_ids:
                    rows.append(dict(seed_row))
    with store.edit(MODULE):
        rows = store.rows(MODULE)
        if not rows:
            rows.append(fresh_packaging_state())
