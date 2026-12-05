/** 装备批次分装（多选调度单发放）接口封装。 */
import { request } from './client'

export interface PkgLine {
  line_id: string
  requirement_id?: string
  name: string
  type?: string
  qty: number
  unit?: string
  equipment_no?: string | null
  equipment_name?: string | null
  status: string
  receiver?: string | null
  signed_at?: string | null
  receipt_id?: string | null
  reason?: string
}

export interface PkgManifest {
  manifest_id: string
  manifest_no: string
  batch_id: string
  dispatch_id: number
  dispatch_no: string
  fire_id: string
  team_id: string
  team_name: string
  segment?: string
  status: string
  created_at?: string
  signer?: string | null
  receiver?: string | null
  signed_at?: string | null
  receipt_id?: string | null
  lines: PkgLine[]
  supplement_for_requisition?: string
  responsibility?: { replenish_confirm_owner: string; pickup_owner: string }
}

export interface PkgBatch {
  batch_id: string
  batch_no: string
  name: string
  fire_id: string
  fire_name: string
  dispatch_ids: number[]
  operator: string
  created_at: string
  status: string
  note?: string
  manifest_ids: string[]
  linked_requisition_id?: string
}

export interface PkgReceiptItem {
  line_id?: string
  requirement_id?: string
  equipment_no?: string
  name: string
  qty?: number
  receiver?: string
}

export interface PkgReceipt {
  receipt_id: string
  receipt_no: string
  kind: string
  batch_id?: string
  manifest_id: string
  dispatch_id?: number
  dispatch_no?: string
  fire_id?: string
  team_id?: string
  team_name?: string
  segment?: string
  receiver: string
  operator?: string
  signed_at: string
  immutable?: boolean
  items: PkgReceiptItem[]
  note?: string
}

export interface PkgUnit {
  equipment_no: string
  name: string
  type: string
  batch_no?: string
  inspection_result?: string
  qualified?: boolean | null
  location?: string
  status: string
  fire_id?: string
  team_id?: string | null
  holder?: string | null
  active_manifest_id?: string | null
  receipt_id?: string | null
  note?: string
}

export interface PkgInspection {
  inspection_id: string
  receipt_no?: string
  title: string
  batch_no: string
  equipment_nos: string[]
  conclusion: string
  received_at?: string
  registered_at?: string
  registered_by?: string
  status: string
  confirm_operator?: string | null
  confirmed_at?: string | null
  note?: string
}

export interface PkgRequisition {
  requisition_id: string
  requisition_no: string
  title: string
  dispatch_id: number
  dispatch_no: string
  fire_id: string
  team_id: string
  team_name: string
  requirement_id?: string
  item_name: string
  qty: number
  original_equipment_no?: string | null
  requested_by?: string
  created_at: string
  status: string
  confirm_owner?: string
  pickup_owner?: string
  replenish_confirm_operator?: string | null
  reopened_at?: string | null
  reopen_operator?: string | null
  supplement_batch_id?: string | null
  supplement_manifest_id?: string | null
  issued_equipment_no?: string
  note?: string
}

export interface PkgTask {
  task_id: string
  code: string
  title: string
  segment?: string
  kind: string
  handler: string
  handler_role?: string
  allow_independent_first?: boolean
  rule?: string
  deliverable?: string
  status: string
  result?: string | null
  operator?: string | null
  completed_at?: string | null
  gate?: { pump_requirement: string; teams: string[] }
  blocked_reason?: string
}

export interface PkgApplication {
  application_id: string
  application_no: string
  title: string
  fire_id: string
  fire_name: string
  registered_by: string
  registered_at: string
  status: string
  confirmed_at?: string | null
  confirm_operator?: string | null
  tasks: PkgTask[]
  callback_ids?: string[]
}

export interface PkgCallback {
  callback_id: string
  application_id: string
  seq: number
  title: string
  kind: string
  created_at: string
  status: string
  suspended_at?: string | null
  suspend_operator?: string | null
  reason?: string
  operator?: string
  result?: string
}

export interface PkgEvent {
  event_id: string
  at: string
  type: string
  actor: string
  ref?: string | null
  message: string
}

export interface DispatchCandidate {
  id: number
  dispatch_no: string
  fire_id: string
  fire_key: string
  fire_name: string
  team_id: string
  team_name: string
  segment?: string
  status: string
  headcount?: string
  carry: string
  commander?: string
  depart_time?: string
  remark?: string
  requirements: {
    requirement_id?: string
    name: string
    type?: string
    qty: number
    unit?: string
  }[]
}

export interface CoverageRow {
  requirement_id?: string
  name: string
  type?: string
  required_qty: number
  received_qty: number
  allocated_qty: number
  shortage_qty: number
  status: string
  details: string[]
  failed_units: { manifest_no: string; equipment_no?: string; reason: string }[]
}

export interface Coverage {
  dispatch_id: number
  dispatch_no: string
  fire_id: string
  fire_name: string
  team_id: string
  team_name: string
  segment?: string
  complete: boolean
  shortage_count: number
  shortage_qty: number
  manifest_ids: string[]
  requirements: CoverageRow[]
  missing: { requirement_id?: string; name: string; shortage_qty: number; reason: string }[]
  can_reapply: boolean
}

export interface PkgState {
  id: number
  status: string
  title: string
  fire_contexts: { fire_id: string; name: string; segments?: string[]; [k: string]: unknown }[]
  teams: { team_id: string; name: string; segment?: string; leader?: string; receiver?: string }[]
  actors: { actor_id: string; name: string; role: string; duty: string }[]
  units: PkgUnit[]
  inspections: PkgInspection[]
  batches: PkgBatch[]
  manifests: PkgManifest[]
  receipts: PkgReceipt[]
  requisitions: PkgRequisition[]
  applications: PkgApplication[]
  callbacks: PkgCallback[]
  coverage_checks: unknown[]
  events: PkgEvent[]
  dispatch_catalog: DispatchCandidate[]
  [key: string]: unknown
}

export interface PkgActionResult {
  ok: boolean
  message: string
  duplicated?: boolean
  [key: string]: unknown
}

async function getJson<T>(path: string): Promise<T> {
  const response = await request(path)
  if (!response.ok) throw new Error(`接口 ${path} 返回 ${response.status}`)
  return (await response.json()) as T
}

async function postJson<T = PkgActionResult>(path: string, body: Record<string, unknown> = {}): Promise<T> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  const data = (await response.json().catch(() => ({}))) as T & { message?: string; detail?: string }
  if (!response.ok) {
    throw new Error(data.message || data.detail || `接口 ${path} 返回 ${response.status}`)
  }
  return data
}

const BASE = '/api/equipment-packaging'

export const packagingApi = {
  state: () => getJson<PkgState>(`${BASE}/state`),
  coverageAll: () => getJson<{ items: Coverage[]; total: number }>(`${BASE}/coverage`),
  createBatch: (body: {
    dispatch_ids: number[]
    operator?: string
    name?: string
    note?: string
    allocations?: { dispatch_id: number; requirement_id: string; equipment_no: string }[]
  }) => postJson<PkgActionResult & { batch?: PkgBatch; manifests?: PkgManifest[] }>(`${BASE}/batches`, body),
  signManifest: (manifestId: string, body: { receiver: string; operator?: string; note?: string; line_ids?: string[] }) =>
    postJson<PkgActionResult & { receipt?: PkgReceipt; manifest?: PkgManifest }>(
      `${BASE}/manifests/${encodeURIComponent(manifestId)}/sign`, body),
  confirmInspection: (inspectionId: string, body: { operator?: string; note?: string } = {}) =>
    postJson(`${BASE}/inspections/${encodeURIComponent(inspectionId)}/confirm`, body),
  suspendCallback: (applicationId: string, body: { operator?: string; reason?: string } = {}) =>
    postJson(`${BASE}/applications/${encodeURIComponent(applicationId)}/suspend-first-callback`, body),
  completeTask: (taskId: string, body: { operator?: string; result?: string; note?: string } = {}) =>
    postJson(`${BASE}/tasks/${encodeURIComponent(taskId)}/complete`, body),
  confirmNorthCheck: (body: { operator?: string; result?: string; note?: string } = {}) =>
    postJson(`${BASE}/north-check/confirm`, body),
  reopenRequisition: (requisitionId: string, body: { operator?: string; equipment_no?: string; note?: string } = {}) =>
    postJson<PkgActionResult & { requisition?: PkgRequisition; batch?: PkgBatch; manifest?: PkgManifest;
      responsibility?: { replenish_confirm_owner: string; pickup_owner: string } }>(
      `${BASE}/requisitions/${encodeURIComponent(requisitionId)}/reopen`, body),
  jointTest: (applicationId: string, body: { operator?: string; result?: string; note?: string } = {}) =>
    postJson<PkgActionResult & { application?: PkgApplication; callback?: PkgCallback }>(
      `${BASE}/applications/${encodeURIComponent(applicationId)}/joint-test`, body),
  verifyDispatch: (ref: string | number, body: { operator?: string } = {}) =>
    postJson<PkgActionResult & { coverage?: Coverage }>(
      `${BASE}/dispatch-orders/${encodeURIComponent(String(ref))}/verify`, body),
  reapply: (ref: string | number, body: { operator?: string; reason?: string } = {}) =>
    postJson<PkgActionResult & { requisition?: PkgRequisition; coverage?: Coverage }>(
      `${BASE}/dispatch-orders/${encodeURIComponent(String(ref))}/reapply`, body),
  reset: () => postJson(`${BASE}/reset`, {}),
}
