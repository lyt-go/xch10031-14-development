<template>
  <section class="pkg-console" data-testid="packaging-console">
    <div class="pkg-head">
      <div class="pkg-head-text">
        <h3>装备批次分装 · 多选调度单发放</h3>
        <p>
          勾选<b>同一火情</b>上的多条调度指令一次分装，各队从自己的出发指令取得
          <b>分装签领清单</b>，签领后形成凭条；清单被调度指令消费以核对出发装备，
          未领足项可见待补明细并可重新申请。
        </p>
      </div>
      <div class="pkg-head-actions">
        <button class="btn" data-testid="pkg-reload" type="button" :disabled="loading" @click="loadAll">
          {{ loading ? '加载中…' : '刷新分装状态' }}
        </button>
        <button
          class="btn ghost"
          data-testid="pkg-reset"
          type="button"
          :class="{ 'pkg-armed': resetArmed }"
          @click="onReset"
        >
          {{ resetArmed ? '再点一次确认重置' : '重置东坡场景' }}
        </button>
      </div>
    </div>

    <div v-if="banner" class="pkg-banner" :class="banner.ok ? 'is-ok' : 'is-err'" data-testid="pkg-message">
      <span>{{ banner.text }}</span>
      <button class="pkg-banner-close" type="button" aria-label="关闭提示" @click="banner = null">×</button>
    </div>

    <div v-if="state" class="pkg-stats">
      <div class="pkg-stat"><span>分装批次</span><strong>{{ state.batches.length }}</strong></div>
      <div class="pkg-stat"><span>签领清单</span><strong>{{ state.manifests.length }}</strong></div>
      <div class="pkg-stat"><span>签收凭条</span><strong>{{ state.receipts.length }}</strong></div>
      <div class="pkg-stat"><span>实物设备台账</span><strong>{{ state.units.length }}</strong></div>
      <div class="pkg-stat"><span>待补指令</span><strong :class="{ 'pkg-text-bad': pendingCoverageCount > 0 }">{{ pendingCoverageCount }}</strong></div>
    </div>

    <nav class="pkg-tabs" role="tablist">
      <button
        v-for="t in TABS"
        :key="t.key"
        class="pkg-tab"
        :class="{ active: tab === t.key }"
        :data-testid="`pkg-tab-${t.key}`"
        type="button"
        role="tab"
        :aria-selected="tab === t.key"
        @click="openTab(t.key)"
      >
        {{ t.label }}
      </button>
    </nav>

    <div v-if="!state" class="pkg-loading">正在读取分装域数据…</div>

    <!-- =============== 演练流程 =============== -->
    <div v-else-if="tab === 'scenario'" class="pkg-panel" data-testid="pkg-panel-scenario">
      <div class="pkg-scenario-title">
        <div>
          <h4>东坡逃生保障线（北段 + 南段）处置演练</h4>
          <p class="pkg-muted">
            北队已签 <code>WP-001</code>（原凭条保留序号与领取人周北望）；南队泵
            <code>WP-002</code> 待迟到批检回执确认；指挥席申请含「北段独立检查 + 南北共同试水」。
          </p>
        </div>
        <span class="pkg-badge" :class="statusClass(scenarioApp?.status ?? '')" data-testid="pkg-app-status">
          出发申请：{{ scenarioApp?.status ?? '—' }}
        </span>
      </div>

      <ol class="pkg-steps">
        <li class="pkg-step" data-testid="pkg-step-inspection">
          <div class="pkg-step-main">
            <div class="pkg-step-title">
              <span class="pkg-step-no">1</span>
              确认迟到的批次批检回执
              <span class="pkg-badge" :class="statusClass(scenarioInspection?.status ?? '')">{{ scenarioInspection?.status }}</span>
            </div>
            <p class="pkg-step-desc">
              {{ scenarioInspection?.receipt_no }}：批次 {{ scenarioInspection?.batch_no }}（设备
              {{ scenarioInspection?.equipment_nos.join('、') }}）结论「{{ scenarioInspection?.conclusion }}」。
              确认后南队泵行失效，并挂起共同申请首次回包
              <code>{{ cbFirst?.callback_id }}</code>（当前：{{ cbFirst?.status }}）。
            </p>
          </div>
          <button
            class="btn primary"
            data-testid="pkg-confirm-inspection"
            type="button"
            :disabled="busyKey === 'inspection' || scenarioInspection?.status === '已确认'"
            @click="doConfirmInspection"
          >
            {{ scenarioInspection?.status === '已确认' ? '回执已确认' : '确认批检回执（失效并挂起首次回包）' }}
          </button>
        </li>

        <li class="pkg-step" data-testid="pkg-step-north">
          <div class="pkg-step-main">
            <div class="pkg-step-title">
              <span class="pkg-step-no">2</span>
              北队从调度出发清单确认北段独立检查
              <span class="pkg-badge" :class="statusClass(northTask?.status ?? '')">{{ northTask?.status }}</span>
            </div>
            <p class="pkg-step-desc">
              原经办人 <b>{{ northTask?.handler }}</b>（{{ northTask?.handler_role }}）可独立先做并交回该段结果，
              不必等待南队补泵。
            </p>
            <textarea
              v-model="northResult"
              class="pkg-textarea"
              data-testid="pkg-north-result"
              rows="2"
              placeholder="可填写北段检查交回结果；留空使用登记的标准交付结论"
              :disabled="northTask?.status === '已交回' || northTask?.status === '已完成'"
            ></textarea>
            <p v-if="northTask?.result" class="pkg-step-result" data-testid="pkg-north-result-shown">
              已交回：{{ northTask.result }}（经办人 {{ northTask.operator }}）
            </p>
          </div>
          <button
            class="btn primary"
            data-testid="pkg-north-check"
            type="button"
            :disabled="busyKey === 'north' || northTask?.status === '已交回' || northTask?.status === '已完成'"
            @click="doNorthCheck"
          >
            {{ northTask?.status === '已交回' || northTask?.status === '已完成' ? '北段结果已交回' : '原经办人确认北段检查并交回结果' }}
          </button>
        </li>

        <li class="pkg-step" data-testid="pkg-step-reopen">
          <div class="pkg-step-main">
            <div class="pkg-step-title">
              <span class="pkg-step-no">3</span>
              另一人（库管）从库房重新打开原领用请求
              <span class="pkg-badge" :class="statusClass(scenarioReq?.status ?? '')">{{ scenarioReq?.status }}</span>
            </div>
            <p class="pkg-step-desc">
              原领用请求 <code>{{ scenarioReq?.requisition_no }}</code>（{{ scenarioReq?.item_name }}×{{ scenarioReq?.qty }}，
              原泵 {{ scenarioReq?.original_equipment_no }}）。补件确认责任：
              <b>{{ scenarioReq?.confirm_owner }}</b>；备用泵待领责任：<b>{{ scenarioReq?.pickup_owner }}</b>。
              重开后配发合格备用泵 <code>WP-003</code> 并生成南队补充分装清单。
            </p>
          </div>
          <button
            class="btn primary"
            data-testid="pkg-reopen-req"
            type="button"
            :disabled="busyKey === 'reopen' || !!scenarioReq?.supplement_manifest_id"
            @click="doReopen"
          >
            {{ scenarioReq?.supplement_manifest_id ? `原请求已重开（清单 ${scenarioReq.supplement_manifest_id}）` : '库管重新打开原领用请求 · 配发 WP-003' }}
          </button>
        </li>

        <li class="pkg-step" data-testid="pkg-step-sign-south">
          <div class="pkg-step-main">
            <div class="pkg-step-title">
              <span class="pkg-step-no">4</span>
              南队签领备用泵（新收货凭条仅一份）
              <span class="pkg-badge" :class="statusClass(southPumpLine?.status ?? '待生成')">
                {{ southPumpLine ? southPumpLine.status : '待库管重开请求' }}
              </span>
            </div>
            <p class="pkg-step-desc">
              <template v-if="southSupplementManifest">
                补充分装清单 <code>{{ southSupplementManifest.manifest_no }}</code>
                （{{ southSupplementManifest.manifest_id }}）：设备
                <code>{{ southPumpLine?.equipment_no }}</code>
                「{{ southPumpLine?.equipment_name }}」；签收后生成南队新凭条
                <code>RCPT-{{ southSupplementManifest.manifest_id.replace('MF-', '') }}</code>。
              </template>
              <template v-else>完成第 3 步后，此处出现南队备用泵签领清单。</template>
            </p>
            <label v-if="southSupplementManifest && southPumpLine?.status !== '已签收'" class="pkg-inline-field">
              <span>领取人</span>
              <input v-model="southReceiver" data-testid="pkg-south-receiver" class="pkg-input" />
            </label>
            <p v-if="southPumpLine?.status === '已签收'" class="pkg-step-result" data-testid="pkg-south-signed-shown">
              南队已于 {{ southPumpLine.signed_at }} 由 {{ southPumpLine.receiver }} 签领 {{ southPumpLine.equipment_no }}，
              凭条 {{ southPumpLine.receipt_id }}（重复提交不会再出第二份）。
            </p>
          </div>
          <button
            class="btn primary"
            data-testid="pkg-sign-south-spare"
            type="button"
            :disabled="busyKey === 'sign-south' || !southSupplementManifest || southPumpLine?.status === '已签收'"
            @click="doSignSouth"
          >
            {{ southPumpLine?.status === '已签收' ? '南队备用泵已签领' : '南队签领备用泵 WP-003' }}
          </button>
        </li>

        <li class="pkg-step" data-testid="pkg-step-joint">
          <div class="pkg-step-main">
            <div class="pkg-step-title">
              <span class="pkg-step-no">5</span>
              再办南北共同试水，确认出发申请
              <span class="pkg-badge" :class="statusClass(scenarioApp?.status ?? '')">{{ scenarioApp?.status }}</span>
            </div>
            <p class="pkg-step-desc">
              闸门要求北队 <code>WP-001</code> 与南队 <code>WP-003</code> 均为合格且有效签收。
              首次回包 <code>CB-DP-001</code> 保持「{{ cbFirst?.status }}」历史；试水合格后出具新回包
              <code>{{ cbSecond?.callback_id ?? 'CB-DP-002' }}</code>。
            </p>
            <p v-if="jointTask?.result" class="pkg-step-result" data-testid="pkg-joint-result-shown">{{ jointTask.result }}</p>
          </div>
          <button
            class="btn primary"
            data-testid="pkg-joint-test"
            type="button"
            :disabled="busyKey === 'joint' || scenarioApp?.status === '已确认'"
            @click="doJoint"
          >
            {{ scenarioApp?.status === '已确认' ? '共同试水已完成 · 申请已确认' : '办理南北共同试水' }}
          </button>
        </li>
      </ol>

      <div class="pkg-callback-row">
        <div v-for="cb in state.callbacks.filter((c) => c.application_id === SCENARIO_APP_ID)" :key="cb.callback_id"
          class="pkg-callback" :data-testid="`pkg-callback-${cb.callback_id}`">
          <strong>{{ cb.callback_id }} · {{ cb.title }}</strong>
          <span class="pkg-badge" :class="statusClass(cb.status)">{{ cb.status }}</span>
          <p v-if="cb.reason">{{ cb.reason }}</p>
          <p v-if="cb.result">{{ cb.result }}</p>
        </div>
      </div>
    </div>

    <!-- =============== 多选新建分装 =============== -->
    <div v-else-if="tab === 'create'" class="pkg-panel" data-testid="pkg-panel-create">
      <div class="pkg-create-bar">
        <label class="pkg-inline-field">
          <span>分装经办人（库管）</span>
          <input v-model="createOperator" class="pkg-input" data-testid="pkg-create-operator" />
        </label>
        <div class="pkg-create-hint">
          已选 <b>{{ selectedIds.length }}</b> 条调度单；
          <span v-if="mixedFire" class="pkg-text-bad" data-testid="pkg-mixed-fire">
            所选指令分属 {{ selectedFireKeys.join('、') }} 等多个火情，提交将被拒绝——一次分装只能包含本火情的调度指令
          </span>
          <span v-else-if="selectedCandidates.length" class="pkg-text-ok">
            同属火情 {{ selectedCandidates[0].fire_key }}，满足一次分装的同火情约束
          </span>
          <span v-else class="pkg-muted">勾选下表调度单开始多选分装</span>
        </div>
        <button
          class="btn primary"
          data-testid="pkg-create-batch"
          type="button"
          :disabled="createBusy || !selectedIds.length || mixedFire"
          @click="submitBatch"
        >
          {{ createBusy ? '分装中…' : '按所选调度单创建分装批次' }}
        </button>
      </div>

      <div class="table-scroll pkg-table-wrap">
        <table class="data-table pkg-table">
          <thead>
            <tr>
              <th class="pkg-col-check">选择</th>
              <th>调度单号</th>
              <th>关联火情</th>
              <th>调度队伍 / 段落</th>
              <th>携带装备（需求）</th>
              <th>本次设备选配</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="d in state.dispatch_catalog" :key="d.id" :data-testid="`pkg-candidate-${d.id}`">
              <td>
                <input
                  type="checkbox"
                  :data-testid="`pkg-select-${d.id}`"
                  :checked="selectedIds.includes(d.id)"
                  @change="toggleSelect(d.id, ($event.target as HTMLInputElement).checked)"
                />
              </td>
              <td><code>{{ d.dispatch_no }}</code><br /><span class="pkg-muted">{{ d.status }} · {{ d.depart_time }}</span></td>
              <td>{{ d.fire_name }}<br /><span class="pkg-muted">{{ d.fire_key }}</span></td>
              <td>{{ d.team_name }}<br /><span class="pkg-muted">{{ d.segment || '跨点/未分段' }}</span></td>
              <td>
                <span v-for="r in d.requirements" :key="r.requirement_id ?? r.name" class="pkg-req-chip">
                  {{ r.name }}×{{ r.qty }}{{ r.unit }}
                </span>
              </td>
              <td class="pkg-alloc-cell">
                <div v-for="r in d.requirements" :key="(r.requirement_id ?? r.name) + '-alloc'" class="pkg-alloc-row">
                  <span class="pkg-alloc-name">{{ r.name }}×{{ r.qty }}</span>
                  <select
                    v-model="allocSel[allocKey(d.id, r.requirement_id)]"
                    class="pkg-input pkg-select"
                    :data-testid="`pkg-alloc-${d.id}-${r.requirement_id ?? r.name}`"
                  >
                    <option value="">自动分配合格在库设备</option>
                    <option v-for="u in state.units" :key="u.equipment_no" :value="u.equipment_no">
                      {{ u.equipment_no }} {{ u.name }}（{{ u.status }}{{ u.qualified === false ? '·不合格' : '' }}）
                    </option>
                  </select>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p class="pkg-muted pkg-foot-note">
        不指定设备号时按需求类型自动匹配「合格 + 在库 + 未被有效清单占用」的实物；同一设备号若已在另一支队的可签收清单中，
        分装会被拒绝。未配到设备的需求行进入「待配发」，随后可在「指令核对补领」中看见待补明细并重新申请。
      </p>
    </div>

    <!-- =============== 批次与清单 =============== -->
    <div v-else-if="tab === 'lists'" class="pkg-panel" data-testid="pkg-panel-lists">
      <div v-for="b in [...state.batches].reverse()" :key="b.batch_id" class="pkg-batch-card" :data-testid="`pkg-batch-${b.batch_id}`">
        <header class="pkg-batch-head">
          <div>
            <h4>{{ b.name }}</h4>
            <p class="pkg-muted">
              批次号 <code>{{ b.batch_no }}</code>（{{ b.batch_id }}） · 火情 {{ b.fire_id }} ·
              经办人 {{ b.operator }} · {{ b.created_at }} · 调度单 {{ b.dispatch_ids.join('、') }}
            </p>
            <p class="pkg-batch-note">{{ b.note }}</p>
          </div>
          <span class="pkg-badge" :class="statusClass(b.status)">{{ b.status }}</span>
        </header>

        <div v-for="mf in manifestsOfBatch(b.batch_id)" :key="mf.manifest_id" class="pkg-manifest" :data-testid="`pkg-manifest-${mf.manifest_id}`">
          <div class="pkg-manifest-head">
            <div>
              <strong>分装签领清单 {{ mf.manifest_no }}</strong>
              <span class="pkg-muted">（{{ mf.manifest_id }}）</span>
              <span class="pkg-sep">｜</span>
              出发指令 <code>{{ mf.dispatch_no }}</code>
              <span class="pkg-sep">｜</span>
              队伍：{{ mf.team_name }}<template v-if="mf.segment">（{{ mf.segment }}）</template>
            </div>
            <span class="pkg-badge" :class="statusClass(mf.status)">{{ mf.status }}</span>
          </div>
          <div class="table-scroll">
            <table class="data-table pkg-table">
              <thead>
                <tr><th>需求项</th><th>配发设备号</th><th>设备名称</th><th>数量</th><th>行状态</th><th>领取人/时间</th></tr>
              </thead>
              <tbody>
                <tr v-for="l in mf.lines" :key="l.line_id" :data-testid="`pkg-line-${l.line_id}`">
                  <td>{{ l.name }}</td>
                  <td><code>{{ l.equipment_no || '—' }}</code></td>
                  <td>{{ l.equipment_name || '—' }}</td>
                  <td>{{ l.qty }}{{ l.unit }}</td>
                  <td>
                    <span class="pkg-badge" :class="statusClass(l.status)">{{ l.status }}</span>
                    <div v-if="l.reason" class="pkg-line-reason">{{ l.reason }}</div>
                  </td>
                  <td>
                    <template v-if="l.receiver">{{ l.receiver }}<br /><span class="pkg-muted">{{ l.signed_at }}</span></template>
                    <span v-else class="pkg-muted">未签收</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div class="pkg-manifest-actions">
            <label class="pkg-inline-field">
              <span>签收领取人</span>
              <input v-model="signReceivers[mf.manifest_id]" class="pkg-input" :data-testid="`pkg-sign-receiver-${mf.manifest_id}`" />
            </label>
            <button
              class="btn primary"
              :data-testid="`pkg-sign-manifest-${mf.manifest_id}`"
              type="button"
              :disabled="busyKey === `sign-${mf.manifest_id}` || !hasSignableLine(mf)"
              @click="doSign(mf)"
            >
              {{ hasSignableLine(mf) ? '签收本清单（幂等）' : '清单已无可签行' }}
            </button>
            <button
              class="btn"
              :data-testid="`pkg-verify-from-list-${mf.dispatch_id}`"
              type="button"
              :disabled="busyKey === `verify-${mf.dispatch_id}`"
              @click="doVerify(mf.dispatch_id)"
            >
              消费清单核对出发装备
            </button>
          </div>
        </div>
      </div>
      <p v-if="!state.batches.length" class="pkg-empty">暂无分装批次，请到「多选新建分装」创建。</p>
    </div>

    <!-- =============== 指令核对补领 =============== -->
    <div v-else-if="tab === 'check'" class="pkg-panel" data-testid="pkg-panel-check">
      <p class="pkg-muted">
        调度指令消费其全部分装签领清单（含原清单与补充分单）逐项核对出发装备；没领足的指令列出待补明细，
        可重新申请，库管复用/重开原领用请求补发。
      </p>
      <div v-for="c in coverageItems" :key="c.dispatch_id" class="pkg-coverage-card" :data-testid="`pkg-coverage-${c.dispatch_id}`">
        <header class="pkg-coverage-head">
          <div>
            <strong><code>{{ c.dispatch_no }}</code></strong>
            <span class="pkg-sep">｜</span>{{ c.fire_id }} · {{ c.team_name }}<template v-if="c.segment">（{{ c.segment }}）</template>
          </div>
          <span class="pkg-badge" :class="c.complete ? 'is-ok-badge' : 'is-bad-badge'" data-testid="`pkg-coverage-status-${c.dispatch_id}`">
            {{ c.complete ? '出发装备已领足' : `待补 ${c.shortage_count} 项 / 共缺 ${c.shortage_qty}` }}
          </span>
        </header>
        <table class="data-table pkg-table">
          <thead>
            <tr><th>所需物品</th><th>需求</th><th>已签收</th><th>已分装待签</th><th>缺口</th><th>核对明细</th></tr>
          </thead>
          <tbody>
            <tr v-for="row in c.requirements" :key="row.requirement_id ?? row.name">
              <td>{{ row.name }}</td>
              <td>{{ row.required_qty }}</td>
              <td>{{ row.received_qty }}</td>
              <td>{{ row.allocated_qty }}</td>
              <td>
                <span v-if="row.shortage_qty > 0" class="pkg-text-bad">{{ row.shortage_qty }}</span>
                <span v-else class="pkg-text-ok">0</span>
              </td>
              <td>
                <ul class="pkg-detail-list">
                  <li v-for="(d, i) in row.details" :key="i">{{ d }}</li>
                </ul>
              </td>
            </tr>
          </tbody>
        </table>
        <div v-if="c.missing.length" class="pkg-missing" data-testid="`pkg-missing-${c.dispatch_id}`">
          <b>待补明细：</b>
          <span v-for="m in c.missing" :key="m.requirement_id ?? m.name" class="pkg-missing-chip">
            {{ m.name }}×{{ m.shortage_qty }}（{{ m.reason }}）
          </span>
        </div>
        <div class="pkg-manifest-actions">
          <button class="btn" :data-testid="`pkg-verify-${c.dispatch_id}`" type="button"
            :disabled="busyKey === `verify-cov-${c.dispatch_id}`" @click="doVerifyCov(c)">
            核对并留痕
          </button>
          <button class="btn primary" :data-testid="`pkg-reapply-${c.dispatch_id}`" type="button"
            :disabled="c.complete || busyKey === `reapply-${c.dispatch_id}`" @click="doReapplyCov(c)">
            {{ c.complete ? '已领足，无需申请' : '重新申请补领' }}
          </button>
        </div>
      </div>
    </div>

    <!-- =============== 凭条与台账 =============== -->
    <div v-else class="pkg-panel" data-testid="pkg-panel-vouchers">
      <h4>签收凭条档案（原凭条不可改写）</h4>
      <div class="table-scroll">
        <table class="data-table pkg-table">
          <thead>
            <tr><th>凭条号</th><th>类型</th><th>清单/批次</th><th>队伍</th><th>领取人</th><th>签收时间</th><th>签收设备明细</th><th>备注</th></tr>
          </thead>
          <tbody>
            <tr v-for="r in state.receipts" :key="r.receipt_id" :data-testid="`pkg-receipt-${r.receipt_id}`">
              <td><code>{{ r.receipt_no }}</code><br /><span class="pkg-muted">{{ r.receipt_id }}</span>
                <span v-if="r.immutable" class="pkg-badge is-warn-badge">原凭条封存</span>
              </td>
              <td>{{ r.kind }}</td>
              <td><code>{{ r.manifest_id }}</code><br /><span class="pkg-muted">{{ r.batch_id }}</span></td>
              <td>{{ r.team_name }}</td>
              <td><b>{{ r.receiver }}</b></td>
              <td>{{ r.signed_at }}</td>
              <td>
                <div v-for="(it, i) in r.items" :key="i" class="pkg-receipt-item">
                  <code>{{ it.equipment_no || '—' }}</code> {{ it.name }}×{{ it.qty ?? 1 }}
                  <span class="pkg-muted">（{{ it.receiver }}）</span>
                </div>
              </td>
              <td class="pkg-note-cell">{{ r.note }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <h4 class="pkg-section-h">装备实物台账（设备号唯一占用）</h4>
      <div class="table-scroll">
        <table class="data-table pkg-table">
          <thead>
            <tr><th>设备号</th><th>名称</th><th>批检批次/结论</th><th>台账状态</th><th>存放地点</th><th>持有/领取人</th><th>占用清单</th></tr>
          </thead>
          <tbody>
            <tr v-for="u in state.units" :key="u.equipment_no" :data-testid="`pkg-unit-${u.equipment_no}`">
              <td><code>{{ u.equipment_no }}</code></td>
              <td>{{ u.name }}</td>
              <td>{{ u.batch_no }}<br /><span :class="u.qualified === false ? 'pkg-text-bad' : 'pkg-text-ok'">{{ u.inspection_result }}</span></td>
              <td><span class="pkg-badge" :class="statusClass(u.status)">{{ u.status }}</span></td>
              <td>{{ u.location }}</td>
              <td>{{ u.holder || '—' }}</td>
              <td><code>{{ u.active_manifest_id || '—' }}</code></td>
            </tr>
          </tbody>
        </table>
      </div>

      <h4 class="pkg-section-h">批检回执与领用请求</h4>
      <div class="pkg-two-col">
        <div>
          <div v-for="ins in state.inspections" :key="ins.inspection_id" class="pkg-doc-card" :data-testid="`pkg-inspection-${ins.inspection_id}`">
            <div class="pkg-doc-head">
              <strong>{{ ins.title }}</strong>
              <span class="pkg-badge" :class="statusClass(ins.status)">{{ ins.status }}</span>
            </div>
            <p class="pkg-muted">{{ ins.receipt_no }} · 批次 {{ ins.batch_no }} · 设备 {{ ins.equipment_nos.join('、') }}</p>
            <p>{{ ins.conclusion }}</p>
            <p class="pkg-muted">登记 {{ ins.registered_at }}（{{ ins.registered_by }}）<template v-if="ins.confirmed_at">；确认 {{ ins.confirmed_at }}（{{ ins.confirm_operator }}）</template></p>
            <button v-if="ins.status !== '已确认'" class="btn primary" :data-testid="`pkg-confirm-inspection-list-${ins.inspection_id}`"
              type="button" :disabled="busyKey === `ins-${ins.inspection_id}`"
              @click="exec(`ins-${ins.inspection_id}`, () => packagingApi.confirmInspection(ins.inspection_id, { operator: '吴库安' }))">
              确认回执
            </button>
          </div>
        </div>
        <div>
          <div v-for="req in state.requisitions" :key="req.requisition_id" class="pkg-doc-card" :data-testid="`pkg-requisition-${req.requisition_id}`">
            <div class="pkg-doc-head">
              <strong>{{ req.title }}</strong>
              <span class="pkg-badge" :class="statusClass(req.status)">{{ req.status }}</span>
            </div>
            <p class="pkg-muted"><code>{{ req.requisition_no }}</code> · {{ req.dispatch_no }} · {{ req.team_name }}</p>
            <p>{{ req.item_name }}×{{ req.qty }}（原设备 {{ req.original_equipment_no || '—' }}）</p>
            <p>补件确认：<b>{{ req.confirm_owner }}</b><br />待领责任：<b>{{ req.pickup_owner }}</b></p>
            <p v-if="req.supplement_manifest_id" class="pkg-text-ok">补充分装清单：<code>{{ req.supplement_manifest_id }}</code>（备用泵 {{ req.issued_equipment_no }}）</p>
            <p class="pkg-muted">{{ req.note }}</p>
          </div>
        </div>
      </div>

      <h4 class="pkg-section-h">处置事件流</h4>
      <ol class="pkg-event-log" data-testid="pkg-event-log">
        <li v-for="ev in [...state.events].reverse()" :key="ev.event_id" :data-testid="`pkg-event-${ev.event_id}`">
          <span class="pkg-event-at">{{ ev.at }}</span>
          <span class="pkg-event-actor">{{ ev.actor }}</span>
          <span class="pkg-event-msg">{{ ev.message }}</span>
        </li>
      </ol>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  packagingApi,
  type Coverage,
  type PkgManifest,
  type PkgState,
} from '@/api/packaging'

const TABS = [
  { key: 'scenario', label: '东坡演练流程' },
  { key: 'create', label: '多选新建分装' },
  { key: 'lists', label: '批次与清单' },
  { key: 'check', label: '指令核对补领' },
  { key: 'vouchers', label: '凭条台账' },
] as const

const SCENARIO_APP_ID = 'APP-DP-JOINT-001'
const SCENARIO_REQ_ID = 'REQ-DP-S-001'
const SCENARIO_INSP_ID = 'PJ-DP-01'
const NORTH_TASK_ID = 'TASK-DP-N-CHECK'

const tab = ref<(typeof TABS)[number]['key']>('scenario')
const state = ref<PkgState | null>(null)
const coverageItems = ref<Coverage[]>([])
const loading = ref(true)
const busyKey = ref('')
const banner = ref<{ ok: boolean; text: string } | null>(null)
const resetArmed = ref(false)

const selectedIds = ref<number[]>([])
const createOperator = ref('吴库安')
const allocSel = ref<Record<string, string>>({})
const createBusy = ref(false)
const signReceivers = ref<Record<string, string>>({})

const northResult = ref('')
const southReceiver = ref('林南溪')

async function loadState() {
  state.value = await packagingApi.state()
  syncReceivers()
}

async function loadCoverage() {
  try {
    const result = await packagingApi.coverageAll()
    coverageItems.value = result.items
  } catch {
    // 核对视图允许稍后手动刷新，不阻断主状态。
  }
}

async function loadAll() {
  loading.value = true
  try {
    await loadState()
    await loadCoverage()
  } catch (error) {
    banner.value = { ok: false, text: error instanceof Error ? error.message : '分装状态读取失败' }
  } finally {
    loading.value = false
  }
}

function syncReceivers() {
  if (!state.value) return
  for (const mf of state.value.manifests) {
    if (signReceivers.value[mf.manifest_id] === undefined) {
      const team = state.value.teams.find((t) => t.team_id === mf.team_id)
      signReceivers.value[mf.manifest_id] = mf.receiver || team?.receiver || ''
    }
  }
}

async function exec(key: string, fn: () => Promise<{ ok: boolean; message: string }>) {
  busyKey.value = key
  banner.value = null
  try {
    const result = await fn()
    if (!result.ok) {
      banner.value = { ok: false, text: result.message }
      return
    }
    banner.value = { ok: true, text: result.message }
    await loadState()
    await loadCoverage()
  } catch (error) {
    banner.value = { ok: false, text: error instanceof Error ? error.message : '操作失败' }
  } finally {
    busyKey.value = ''
  }
}

function openTab(key: string) {
  tab.value = key as (typeof TABS)[number]['key']
  if (key === 'check') void loadCoverage()
}

function statusClass(status: string): string {
  const s = String(status || '')
  if (/已签齐|已确认|已回包|已交回|已完成|在库可用|合格|已办结|已重新打开/.test(s)) return 'pkg-badge is-ok-badge'
  if (/失效|不合格|失败|异常|挂起|不足|bad/i.test(s)) return 'pkg-badge is-bad-badge'
  if (/待|部分|进行|生成|登记|签收/.test(s)) return 'pkg-badge is-warn-badge'
  return 'pkg-badge'
}

// ------------------------------------------------------------- 演练派生状态
const scenarioApp = computed(() => state.value?.applications.find((a) => a.application_id === SCENARIO_APP_ID) ?? null)
const scenarioInspection = computed(() => state.value?.inspections.find((i) => i.inspection_id === SCENARIO_INSP_ID) ?? null)
const scenarioReq = computed(() => state.value?.requisitions.find((r) => r.requisition_id === SCENARIO_REQ_ID) ?? null)
const northTask = computed(() => scenarioApp.value?.tasks.find((t) => t.task_id === NORTH_TASK_ID) ?? null)
const jointTask = computed(() => scenarioApp.value?.tasks.find((t) => t.code === 'JOINT_WATER_TEST') ?? null)
const cbFirst = computed(() => state.value?.callbacks.find((c) => c.callback_id === 'CB-DP-001')
  ?? state.value?.callbacks.find((c) => c.seq === 1) ?? null)
const cbSecond = computed(() => {
  const list = (state.value?.callbacks ?? []).filter((c) => c.application_id === SCENARIO_APP_ID && c.seq === 2)
  return list.length ? list[list.length - 1] : null
})
const southSupplementManifest = computed<PkgManifest | null>(() => {
  const id = scenarioReq.value?.supplement_manifest_id
  return id ? state.value?.manifests.find((m) => m.manifest_id === id) ?? null : null
})
const southPumpLine = computed(() => southSupplementManifest.value?.lines.find(
  (l) => (l.type ?? '').includes('水泵') || l.name.includes('水泵'),
) ?? null)

const pendingCoverageCount = computed(() => coverageItems.value.filter((c) => !c.complete).length)

// ------------------------------------------------------------- 演练动作
async function doConfirmInspection() {
  await exec('inspection', () => packagingApi.confirmInspection(SCENARIO_INSP_ID, { operator: '吴库安' }))
}

async function doNorthCheck() {
  await exec('north', () => packagingApi.confirmNorthCheck({
    operator: '顾北望',
    result: northResult.value.trim() || undefined,
  }))
}

async function doReopen() {
  await exec('reopen', () => packagingApi.reopenRequisition(SCENARIO_REQ_ID, {
    operator: '吴库安',
    equipment_no: 'WP-003',
  }))
}

async function doSignSouth() {
  const mf = southSupplementManifest.value
  if (!mf) {
    banner.value = { ok: false, text: '库管尚未重新打开原领用请求，没有南队备用泵清单' }
    return
  }
  const receiver = southReceiver.value.trim() || '林南溪'
  await exec('sign-south', () => packagingApi.signManifest(mf.manifest_id, { receiver, operator: receiver }))
}

async function doJoint() {
  await exec('joint', () => packagingApi.jointTest(SCENARIO_APP_ID, { operator: '沈指挥' }))
}

async function onReset() {
  if (!resetArmed.value) {
    resetArmed.value = true
    setTimeout(() => { resetArmed.value = false }, 4000)
    return
  }
  resetArmed.value = false
  selectedIds.value = []
  northResult.value = ''
  await exec('reset', () => packagingApi.reset())
  tab.value = 'scenario'
}

// ------------------------------------------------------------- 新建批次
function allocKey(dispatchId: number, requirementId?: string): string {
  return `${dispatchId}::${requirementId ?? ''}`
}

function toggleSelect(id: number, checked: boolean) {
  if (checked) {
    if (!selectedIds.value.includes(id)) selectedIds.value.push(id)
  } else {
    selectedIds.value = selectedIds.value.filter((x) => x !== id)
  }
}

const selectedCandidates = computed(() =>
  (state.value?.dispatch_catalog ?? []).filter((d) => selectedIds.value.includes(d.id)),
)
const selectedFireKeys = computed(() => Array.from(new Set(selectedCandidates.value.map((d) => d.fire_key))))
const mixedFire = computed(() => selectedFireKeys.value.length > 1)

async function submitBatch() {
  if (!selectedIds.value.length) {
    banner.value = { ok: false, text: '请至少勾选一条调度指令' }
    return
  }
  if (mixedFire.value) {
    banner.value = { ok: false, text: '所选调度指令分属不同火情，一次分装只能包含本火情上选择的调度指令' }
    return
  }
  const allocations: { dispatch_id: number; requirement_id: string; equipment_no: string }[] = []
  for (const d of selectedCandidates.value) {
    for (const r of d.requirements) {
      const requirementId = r.requirement_id ?? `RQ-D${d.id}`
      const equipmentNo = allocSel.value[allocKey(d.id, r.requirement_id)]
      if (equipmentNo) allocations.push({ dispatch_id: d.id, requirement_id: requirementId, equipment_no: equipmentNo })
    }
  }
  createBusy.value = true
  banner.value = null
  try {
    const result = await packagingApi.createBatch({
      dispatch_ids: [...selectedIds.value],
      operator: createOperator.value.trim() || '库管',
      allocations,
    })
    if (!result.ok) {
      banner.value = { ok: false, text: result.message }
      return
    }
    banner.value = { ok: true, text: result.message }
    selectedIds.value = []
    allocSel.value = {}
    await loadState()
    await loadCoverage()
    tab.value = 'lists'
  } catch (error) {
    banner.value = { ok: false, text: error instanceof Error ? error.message : '创建分装批次失败' }
  } finally {
    createBusy.value = false
  }
}

// ------------------------------------------------------------- 清单动作
function manifestsOfBatch(batchId: string): PkgManifest[] {
  return (state.value?.manifests ?? []).filter((m) => m.batch_id === batchId)
}

function hasSignableLine(mf: PkgManifest): boolean {
  return mf.lines.some((l) => ['待配发', '待签收', '已分配'].includes(l.status))
}

async function doSign(mf: PkgManifest) {
  const receiver = (signReceivers.value[mf.manifest_id] || '').trim()
  if (!receiver) {
    banner.value = { ok: false, text: `清单 ${mf.manifest_no} 签收前请填写领取人` }
    return
  }
  await exec(`sign-${mf.manifest_id}`, () => packagingApi.signManifest(mf.manifest_id, {
    receiver,
    operator: receiver,
  }))
}

async function doVerify(dispatchId: number) {
  await exec(`verify-${dispatchId}`, () => packagingApi.verifyDispatch(dispatchId, { operator: '调度核对席' }))
}

async function doVerifyCov(c: Coverage) {
  await exec(`verify-cov-${c.dispatch_id}`, () => packagingApi.verifyDispatch(c.dispatch_id, { operator: '调度核对席' }))
}

async function doReapplyCov(c: Coverage) {
  await exec(`reapply-${c.dispatch_id}`, () => packagingApi.reapply(c.dispatch_id, {
    operator: c.team_name,
    reason: '调度指令消费分装清单核对后发现未领足，重新申请补领',
  }))
}

onMounted(() => {
  void loadAll()
})
</script>

<style scoped>
.pkg-console {
  margin: 8px 0 22px;
  padding: 16px;
  background: #fbfdfb;
  border: 1px solid #cfdbd5;
  border-radius: 12px;
}
.pkg-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; }
.pkg-head-text h3 { margin: 0 0 6px; font-size: 19px; color: #163e32; }
.pkg-head-text p { margin: 0; max-width: 920px; font-size: 13px; line-height: 1.7; color: #50665e; }
.pkg-head-actions { display: flex; gap: 8px; flex-shrink: 0; }
.pkg-armed { border-color: #b42318 !important; color: #b42318 !important; }
.pkg-banner {
  display: flex; justify-content: space-between; align-items: center; gap: 12px;
  margin: 12px 0 0; padding: 10px 14px; border-radius: 8px; font-size: 13px; line-height: 1.6;
}
.pkg-banner.is-ok { background: #e8f5ec; border: 1px solid #b7dfc2; color: #17613a; }
.pkg-banner.is-err { background: #fdeceb; border: 1px solid #f3c2bd; color: #b42318; }
.pkg-banner-close { border: none; background: none; font-size: 18px; cursor: pointer; color: inherit; }
.pkg-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 10px; margin: 14px 0; }
.pkg-stat { background: #fff; border: 1px solid #cfdbd5; border-top: 3px solid #708c70; border-radius: 10px; padding: 10px 14px; }
.pkg-stat span { display: block; font-size: 12px; color: #50665e; }
.pkg-stat strong { font: 600 22px/1.5 'IBM Plex Mono', monospace; color: #163e32; }
.pkg-tabs { display: flex; flex-wrap: wrap; gap: 6px; border-bottom: 1px solid #cfdbd5; margin-bottom: 14px; }
.pkg-tab {
  border: 1px solid transparent; border-bottom: none; background: transparent; color: #50665e;
  padding: 9px 16px; border-radius: 8px 8px 0 0; cursor: pointer; font-size: 14px; min-height: 40px;
}
.pkg-tab:hover { background: #eef3ee; }
.pkg-tab.active { background: #fff; border-color: #cfdbd5; color: #163e32; font-weight: 700; position: relative; top: 1px; }
.pkg-panel { background: #fff; border: 1px solid #cfdbd5; border-radius: 0 10px 10px 10px; padding: 16px; }
.pkg-loading, .pkg-empty { padding: 28px; text-align: center; color: #50665e; font-size: 13px; }
.pkg-muted { color: #50665e; font-size: 12.5px; line-height: 1.7; }
.pkg-text-bad { color: #b42318; font-weight: 700; }
.pkg-text-ok { color: #17613a; font-weight: 700; }
.pkg-sep { color: #b6c4bc; margin: 0 4px; }
code { background: #eef3ee; border-radius: 4px; padding: 1px 5px; font-size: 12px; color: #163e32; }
.pkg-badge {
  display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 12px; line-height: 1.7;
  background: #eef2ef; color: #44564d; border: 1px solid #d4ded8; white-space: nowrap;
}
.pkg-badge.is-ok-badge { background: #e8f5ec; color: #17613a; border-color: #b7dfc2; }
.pkg-badge.is-bad-badge { background: #fdeceb; color: #b42318; border-color: #f3c2bd; }
.pkg-badge.is-warn-badge { background: #fff4e0; color: #9a5b06; border-color: #f0d29a; }

/* 演练步骤 */
.pkg-scenario-title { display: flex; justify-content: space-between; align-items: flex-start; gap: 14px; flex-wrap: wrap; }
.pkg-scenario-title h4 { margin: 0 0 4px; font-size: 17px; color: #163e32; }
.pkg-steps { list-style: none; margin: 14px 0 0; padding: 0; display: flex; flex-direction: column; gap: 12px; }
.pkg-step {
  display: flex; justify-content: space-between; align-items: flex-start; gap: 16px;
  border: 1px solid #dce5df; border-radius: 10px; padding: 14px 16px; background: #fcfdfc;
}
.pkg-step-main { flex: 1; min-width: 0; }
.pkg-step-title { display: flex; align-items: center; gap: 8px; font-weight: 700; color: #192e27; font-size: 14.5px; flex-wrap: wrap; }
.pkg-step-no {
  display: inline-grid; place-items: center; width: 22px; height: 22px; border-radius: 50%;
  background: #175849; color: #fff; font-size: 12px; flex-shrink: 0;
}
.pkg-step-desc { margin: 6px 0 0; font-size: 13px; line-height: 1.75; color: #41544b; }
.pkg-step-result { margin: 8px 0 0; padding: 8px 10px; background: #e8f5ec; border-radius: 6px; font-size: 12.5px; color: #17613a; line-height: 1.7; }
.pkg-textarea, .pkg-input, .pkg-select {
  font: inherit; border: 1px solid #9eafa4; border-radius: 6px; padding: 7px 9px; background: #fff; color: #192e27;
}
.pkg-textarea { width: 100%; margin-top: 8px; resize: vertical; }
.pkg-inline-field { display: flex; align-items: center; gap: 8px; margin-top: 8px; font-size: 12.5px; color: #50665e; }
.pkg-inline-field span { white-space: nowrap; }
.pkg-input { min-width: 160px; }
.pkg-step .btn { flex-shrink: 0; margin-top: 2px; }
.pkg-callback-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 10px; margin-top: 16px; }
.pkg-callback { border: 1px dashed #b9c9c0; border-radius: 8px; padding: 10px 12px; background: #f7faf7; font-size: 12.5px; }
.pkg-callback p { margin: 6px 0 0; line-height: 1.7; color: #41544b; }

/* 新建 */
.pkg-create-bar { display: flex; align-items: flex-end; gap: 14px; flex-wrap: wrap; margin-bottom: 12px; }
.pkg-create-hint { flex: 1; min-width: 260px; font-size: 13px; line-height: 1.7; color: #41544b; }
.pkg-table-wrap { max-height: 520px; overflow: auto; }
.pkg-table { font-size: 12.5px; }
.pkg-col-check { width: 42px; text-align: center; }
.pkg-req-chip { display: inline-block; margin: 1px 4px 1px 0; padding: 1px 7px; background: #eef3ee; border-radius: 999px; font-size: 11.5px; color: #344e40; }
.pkg-alloc-cell { min-width: 260px; }
.pkg-alloc-row { display: flex; align-items: center; gap: 6px; margin-bottom: 4px; }
.pkg-alloc-name { width: 110px; flex-shrink: 0; font-size: 12px; color: #41544b; }
.pkg-select { min-width: 0; flex: 1; font-size: 12px; padding: 5px 7px; }
.pkg-foot-note { margin: 10px 2px 0; }

/* 批次清单 */
.pkg-batch-card { border: 1px solid #dce5df; border-radius: 10px; padding: 14px; margin-bottom: 16px; background: #fcfdfc; }
.pkg-batch-head { display: flex; justify-content: space-between; gap: 12px; align-items: flex-start; flex-wrap: wrap; }
.pkg-batch-head h4 { margin: 0 0 4px; font-size: 15.5px; color: #163e32; }
.pkg-batch-head p { margin: 2px 0; }
.pkg-batch-note { font-size: 12.5px; color: #50665e; }
.pkg-manifest { border: 1px solid #e2eae5; border-radius: 8px; padding: 12px; margin-top: 12px; background: #fff; }
.pkg-manifest-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; font-size: 13.5px; }
.pkg-line-reason { margin-top: 3px; font-size: 11.5px; color: #b42318; line-height: 1.5; max-width: 320px; }
.pkg-manifest-actions { display: flex; align-items: flex-end; gap: 10px; flex-wrap: wrap; margin-top: 10px; }
.pkg-manifest-actions .pkg-inline-field { margin-top: 0; }

/* 核对 */
.pkg-coverage-card { border: 1px solid #dce5df; border-radius: 10px; padding: 14px; margin-bottom: 14px; background: #fcfdfc; }
.pkg-coverage-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; font-size: 13.5px; }
.pkg-detail-list { margin: 0; padding-left: 16px; }
.pkg-detail-list li { margin: 2px 0; line-height: 1.6; }
.pkg-missing { margin-top: 10px; padding: 9px 12px; background: #fdeceb; border-radius: 8px; font-size: 12.5px; color: #7a1d14; line-height: 1.8; }
.pkg-missing-chip { display: inline-block; margin: 2px 6px 2px 0; padding: 1px 9px; background: #fff; border: 1px solid #f3c2bd; border-radius: 999px; }

/* 凭条台账 */
.pkg-section-h { margin: 22px 0 10px; font-size: 15.5px; color: #163e32; }
.pkg-receipt-item { font-size: 12px; line-height: 1.7; }
.pkg-note-cell { min-width: 200px; font-size: 12px; color: #50665e; line-height: 1.6; }
.pkg-two-col { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 12px; }
.pkg-doc-card { border: 1px solid #dce5df; border-radius: 10px; padding: 12px 14px; margin-bottom: 12px; background: #fcfdfc; font-size: 13px; }
.pkg-doc-card p { margin: 6px 0; line-height: 1.7; }
.pkg-doc-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
.pkg-event-log { list-style: none; margin: 0; padding: 0; border: 1px solid #dce5df; border-radius: 10px; overflow: hidden; }
.pkg-event-log li { display: grid; grid-template-columns: 140px 90px 1fr; gap: 10px; padding: 8px 12px; font-size: 12.5px; border-bottom: 1px solid #eef2ef; background: #fff; line-height: 1.6; }
.pkg-event-log li:last-child { border-bottom: none; }
.pkg-event-at { color: #50665e; font-family: 'IBM Plex Mono', monospace; }
.pkg-event-actor { font-weight: 700; color: #175849; }
.pkg-event-msg { color: #33473e; }

@media (max-width: 720px) {
  .pkg-step { flex-direction: column; }
  .pkg-step .btn { width: 100%; }
  .pkg-event-log li { grid-template-columns: 1fr; gap: 2px; }
  .pkg-head-actions { width: 100%; }
  .pkg-head-actions .btn { flex: 1; }
}
</style>
