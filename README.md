# 林火防控指挥调度系统

瞭望员、巡护队员和指挥长共同管理森林火险监测预警和扑救调度，记录火情信息和队伍部署，核验火险等级后发布禁火令并启动扑救响应。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 瞭望塔登记 | `watchtower_reg` | 塔台档案 | 塔台编号、所在林区、经纬坐标 |
| 火险等级 | `fire_risk` | 等级评估 | 评估区域、气象因素、植被干燥度 |
| 巡护队伍 | `patrol_team` | 队伍档案 | 队伍编号、所属林区、队伍人数 |
| 值守记录 | `duty_watch` | 值班日志 | 值班人员、值守塔台、班次时段 |
| 火情报告 | `fire_report` | 火情档案 | 发现时间、火点位置、火势描述 |
| 扑救调度 | `dispatch_order` | 调度指令 | 关联火情、调度队伍、调度人数 |
| 隔离带开设 | `fireline_build` | 开设记录 | 关联火情、开设位置、隔离带宽度 |
| 装备使用 | `equipment_use` | 装备档案 | 装备名称、装备类型、存放地点 |
| 航空巡护 | `aerial_patrol` | 飞行任务 | 任务编号、巡护区域、飞行路线 |
| 禁火令发布 | `fireban_issue` | 禁火令 | 令号、发布区域、禁止行为 |
| 培训演练 | `training_exercise` | 演练记录 | 演练名称、演练类型、参与单位 |
| 气象站监测 | `weather_station` | 气象数据 | 监测站点、气温、风速 |
| 过火评估 | `burn_area` | 评估档案 | 关联火情、过火面积、林木损失 |
| 灾后恢复 | `rehab_plan` | 恢复方案 | 关联火情、恢复区域、恢复措施 |
| 宣传行动 | `propaganda_camp` | 宣传活动 | 活动主题、宣传方式、覆盖村组 |
| 违规记录 | `violate_record` | 查处档案 | 违规行为、违规地点、违规人员 |
| 志愿者队伍 | `volunteer_team` | 志愿档案 | 队伍名称、负责人、队伍人数 |
| 经费支出 | `fund_expend` | 经费台账 | 支出项目、资金来源、预算金额 |

## 装备批次分装（多选调度单发放）

「装备使用」模块在通用档案之外新增了**按批次给多条调度指令分装**的领域能力，
前端入口为 `装备使用` 页顶部的「装备批次分装 · 多选调度单发放」控制台
（`frontend/src/views/EquipmentPackagingConsole.vue`，默认打开「东坡演练流程」页签）。

领域数据保存在新模块 `equip_packaging` 的单一聚合文档中
（批次 `batches` → 每调度单一张 `manifests` 分装签领清单 → 签收 `receipts` 凭条，
另有 `units` 设备实物台账、`inspections` 批检回执、`requisitions` 领用请求、
`applications/tasks/callbacks` 出发申请与回包、`events` 事件流），
服务逻辑在 `backend/app/services/packaging.py`，路由在 `backend/app/routers/packaging.py`，
场景种子在 `backend/app/packaging_seed.py` 与 `app/seed.py` 的 `dispatch_order` 4/5/6、
`equipment_use` 4-7 号扩展记录。

### 东坡逃生保障线验收场景（种子初始态）

- 火情 `FR-DP-001` 东坡逃生保障线，分北段（队伍 `TD-DP-N` 北队，领取人周北望，
  原经办人顾北望）与南段（队伍 `TD-DP-S` 南队，领取人林南溪，库管吴库安）；
  `dispatch_order` id=4 `DO-DP-N`、id=5 `DO-DP-S` 同属本火情，id=6 `DO-DP-S-X`
  是同一南队在别的火点 `FR-002` 的增援单（跨火情隔离对照）。
- 北队已签水泵 `WP-001`，原分装凭条 `RCPT-DP-N-001`（`immutable`）永久保留
  设备序号与领取人周北望；南队原泵 `WP-002` 已分装待签，迟到批检回执
  `PJ-DP-01`（批次 `WPPC-2026-11` 不合格）已登记待确认。
- 出发申请 `APP-DP-JOINT-001`（已登记未确认）含 `TASK-DP-N-CHECK` 北段独立检查
  （允许原经办人独立先做并交回结果）与 `TASK-DP-J-TEST` 南北共同试水
  （闸门：两队均有合格且已签收的水泵）；首次回包 `CB-DP-001` 已生成。
- 库管另有合格备用泵 `WP-003`（`WP-004` 同库）；南队原领用请求
  `REQ-DP-S-001` 待回执确认后由库管重新打开并补发 `WP-003`。

标准处置链路（接口与界面按钮一一对应，全部幂等）：

1. `POST /api/equipment-packaging/inspections/PJ-DP-01/confirm`
   → `WP-002` 与清单泵行置失效、`CB-DP-001` 挂起、共同试水任务条件不足；
2. `POST /api/equipment-packaging/tasks/TASK-DP-N-CHECK/complete`
   `{"operator":"顾北望","result":"…"}` → 北段独立检查交回（与第 3 步互不阻断）；
3. `POST /api/equipment-packaging/requisitions/REQ-DP-S-001/reopen`
   `{"operator":"吴库安","equipment_no":"WP-003"}`
   → 库管补件确认、生成南队补充分装清单并锁定 `WP-003`（责任字段
   `responsibility.replenish_confirm_owner=吴库安（库管）`、
   `pickup_owner=林南溪（南队领取人）`）；
4. `POST /api/equipment-packaging/manifests/{supplement_manifest_id}/sign`
   `{"receiver":"林南溪"}` → 南队新凭条 `RCPT-DP-S-002-BL` 仅此一份，重复签收幂等；
5. `POST /api/equipment-packaging/applications/APP-DP-JOINT-001/joint-test`
   `{"operator":"沈指挥"}` → 闸门校验 `WP-001`+`WP-003` 均合格签收 →
   共同试水完成、申请确认、出具 `CB-DP-002`，`CB-DP-001` 保持挂起留痕。

### 主要接口（前缀 `/api/equipment-packaging`，业务失败统一 `200 + {ok:false,message}`）

| 方法与路径 | 作用 |
| --- | --- |
| `GET /state` | 分装域完整读模型（含 `dispatch_catalog` 候选调度单） |
| `GET /dispatch-orders`、`GET /coverage`、`GET /dispatch-orders/{ref}/coverage` | 多选候选目录；调度指令消费清单的出发装备核对与待补明细 |
| `POST /batches` | 多选调度单建分装批次：`{dispatch_ids:[4,5], operator, allocations:[{dispatch_id,requirement_id,equipment_no}]}`；跨火情（含同队伍跨火点）拒绝；设备号唯一占用校验；不指定设备自动分配合格在库泵 |
| `POST /manifests/{id}/sign` | 清单签收 `{receiver, operator?, line_ids?}`，按清单出唯一凭条，重复提交幂等 |
| `POST /inspections/{id}/confirm` | 确认迟到批检回执：失效设备/清单行、挂起首次回包 |
| `POST /applications/{id}/suspend-first-callback` | 单独挂起首次回包（幂等） |
| `POST /tasks/{task_id}/complete`、`POST /north-check/confirm` | 原经办人完成北段独立检查并交回结果 |
| `POST /requisitions/{id}/reopen` | 库管重新打开原领用请求、补件确认并配发备用泵 |
| `POST /applications/{id}/joint-test` | 两队合格水泵闸门通过后办理共同试水、确认申请、出新回包 |
| `POST /dispatch-orders/{ref}/verify`、`POST /dispatch-orders/{ref}/reapply` | 核对留痕；待补指令重新申请（在途原请求复用，否则新建补领请求） |
| `GET /batches|manifests|receipts|units|inspections|requisitions|applications/{id}|events` | 各子集合查询 |
| `POST /units` | 登记带唯一设备号的实物装备 `{equipment_no,name,type,batch_no,qualified,location}` |
| `POST /commands` | 中文动作统一入口，如 `{"action":"确认批检回执","inspection_id":"PJ-DP-01"}`、`{"action":"创建分装批次","dispatch_ids":[4,5]}` |
| `POST /reset` | 把东坡场景恢复到初始种子态（界面为两次点击确认） |

不变量由服务层事务保证：一次分装只含同一火情的所选调度指令；同一设备号不能同时
占用两支队的有效（未失效）清单；北队 `WP-001` 原凭条与南队 `WP-003` 新凭条各一份；
两条处置线使用独立短事务，并发执行互不阻断（验收脚本含双线程并发核对）。

### 验收脚本

```bash
cd backend
.venv/bin/python scripts/verify_packaging_scenario.py                 # 进程内 56 项断言（临时 SQLite）
WORKBENCH_DB=/tmp/pkg_http.sqlite3 .venv/bin/uvicorn app.main:app --port 8012 &
.venv/bin/python scripts/verify_packaging_scenario.py --http http://127.0.0.1:8012
```

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
