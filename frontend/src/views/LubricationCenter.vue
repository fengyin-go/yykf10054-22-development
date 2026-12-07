<template>
  <section class="page center-page" data-testid="lubrication-center">
    <header class="page-head">
      <div>
        <h2>润滑诊断中心 · 跨采样日时效证据</h2>
        <p class="page-desc">
          值班员按同类设备设置粘度范围与采样有效期（7 天上限）；系统按设备证据阈值复算油样，
          出具可逐样复算的润滑不良采信结论，并在告警关联诊断详情展示当班合规样例。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="s11-reset" type="button" :disabled="busy" @click="resetScenario">
          载入 S11 演示场景
        </button>
        <button class="btn primary" data-testid="s11-script" type="button" :disabled="busy" @click="runScript">
          一键演练完整剧情
        </button>
      </div>
    </header>

    <p v-if="pageMessage" class="banner" data-testid="page-message" role="status">{{ pageMessage }}</p>

    <div class="stat-row">
      <article class="stat-card"><span class="stat-label">台账设备</span><strong class="stat-value">{{ devices.length }}</strong></article>
      <article class="stat-card"><span class="stat-label">登记油样</span><strong class="stat-value">{{ samples.length }}</strong></article>
      <article class="stat-card"><span class="stat-label">诊断单</span><strong class="stat-value">{{ cases.length }}</strong></article>
      <article class="stat-card"><span class="stat-label">待签诊断</span><strong class="stat-value">{{ countStatus('待签') }}</strong></article>
      <article class="stat-card"><span class="stat-label">待重新取样</span><strong class="stat-value">{{ countStatus('待重新取样') }}</strong></article>
      <article class="stat-card"><span class="stat-label">重取通知</span><strong class="stat-value">{{ notices.length }}</strong></article>
    </div>

    <!-- 1. 规则配置 -->
    <section class="panel" data-testid="rule-config-panel">
      <h3>① 同类设备诊断规则配置（粘度范围 + 采样有效期）</h3>
      <form class="analysis-form rule-form" @submit.prevent="submitRule">
        <label>设备类型
          <input v-model="ruleForm.equipment_type" data-testid="rule-equipment-type" list="device-type-options"
                 placeholder="如：往复式柱塞泵" required />
        </label>
        <datalist id="device-type-options">
          <option v-for="t in deviceTypes" :key="t" :value="t" />
        </datalist>
        <label>粘度下限 (cSt)
          <input v-model="ruleForm.viscosity_min" data-testid="rule-viscosity-min" type="number" step="0.1" required />
        </label>
        <label>粘度上限 (cSt)
          <input v-model="ruleForm.viscosity_max" data-testid="rule-viscosity-max" type="number" step="0.1" />
        </label>
        <label>采样有效期(天，≤7)
          <input v-model.number="ruleForm.validity_days" data-testid="rule-validity-days" type="number" min="1" max="7" required />
        </label>
        <label>设备证据阈值(份)
          <input v-model.number="ruleForm.evidence_threshold" data-testid="rule-threshold" type="number" min="1" required />
        </label>
        <label>值班员
          <input v-model="ruleForm.operator" data-testid="rule-operator" placeholder="值班员姓名" />
        </label>
        <button class="btn primary" data-testid="rule-submit" type="submit" :disabled="ruleSaving">
          {{ ruleSaving ? '保存中…' : '保存并生效规则' }}
        </button>
      </form>
      <p class="hint">判定口径：粘度低于下限记为粘度下降；采样日晚于诊断日的样品剔除；
        仅当 <code>0 ≤ 诊断日−采样日 ≤ 有效期</code> 且粘度值/单位有效时才算有效样；
        有效下降样份数 ≥ 设备证据阈值才采信润滑不良。</p>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr><th>规则编号</th><th>设备类型</th><th>粘度范围(cSt)</th><th>有效期(天)</th><th>证据阈值</th><th>状态</th><th>最近配置</th></tr>
          </thead>
          <tbody>
            <tr v-for="item in rules" :key="item.rule.id">
              <td>{{ item.config['规则编号'] || item.rule['规则编号'] }}</td>
              <td>{{ item.config['设备类型'] || item.rule['设备类型'] || '—' }}</td>
              <td>[{{ item.config['粘度下限'] ?? '—' }}, {{ item.config['粘度上限'] ?? '∞' }}]</td>
              <td>{{ item.config['采样有效期天数'] ?? '—' }}（上限 7）</td>
              <td>{{ item.config['证据阈值'] ?? '—' }}</td>
              <td><span class="badge" :class="statusClass(item.rule.status)">{{ item.rule.status }}</span></td>
              <td>{{ item.rule.last_configured_at || '—' }}</td>
            </tr>
            <tr v-if="!rules.length"><td colspan="7" class="empty-state">尚未配置润滑不良规则，请先在上方保存。</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 2. 油样登记与更正 -->
    <section class="panel" data-testid="samples-panel">
      <h3>② 油样台账与采样日期更正（更正全程留痕，诊断按最新日期复算）</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr><th>油样编号</th><th>设备编号</th><th>采样日期</th><th>粘度数值</th><th>单位</th><th>状态</th><th>更正</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="row in samples" :key="String(row.id)" :data-testid="`sample-row-${row.id}`">
              <td>{{ row['油样编号'] }}</td>
              <td>{{ row['设备编号'] || '—' }}</td>
              <td>{{ row['采样日期'] }}</td>
              <td>{{ row['粘度数值'] }}</td>
              <td>{{ row['粘度单位'] || '未登记' }}</td>
              <td><span class="badge" :class="statusClass(row.status)">{{ row.status }}</span></td>
              <td>
                <span v-if="row.corrected" class="badge warn">已更正 {{ (row.corrections || []).length }} 次</span>
                <span v-else class="muted">—</span>
              </td>
              <td class="row-actions">
                <button class="link" :data-testid="`correct-${row.id}`" type="button" @click="openCorrection(row)">更正日期/粘度</button>
              </td>
            </tr>
            <tr v-if="!samples.length"><td colspan="8" class="empty-state">暂无油样，可在“润滑油分析”模块登记，或载入 S11 演示场景。</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 3. 诊断试算与办理 -->
    <section class="panel" data-testid="trial-panel">
      <h3>③ 告警关联诊断试算与值班员签发</h3>
      <form class="analysis-form trial-form" @submit.prevent="submitTrial">
        <label>设备
          <select v-model="trialForm.device_code" data-testid="trial-device" required>
            <option value="" disabled>选择台账设备</option>
            <option v-for="d in devices" :key="String(d.id)" :value="d['设备编号']">
              {{ d['设备编号'] }} · {{ d['设备名称'] }}（{{ d['设备类型'] }}，阈值 {{ d['证据阈值'] || 1 }}）
            </option>
          </select>
        </label>
        <label>关联告警编号
          <input v-model="trialForm.alarm_ref" data-testid="trial-alarm" placeholder="如 ALM-20261207-01" />
        </label>
        <label>实际诊断发生时间
          <input v-model="trialForm.diagnosis_time" data-testid="trial-time" type="datetime-local" required />
        </label>
        <label>值班员
          <input v-model="trialForm.operator" data-testid="trial-operator" />
        </label>
        <button class="btn" data-testid="trial-preview" type="button" :disabled="busy" @click="previewEvidence">先复算证据</button>
        <button class="btn primary" data-testid="trial-submit" type="submit" :disabled="busy">发起试算并生成诊断单</button>
      </form>
      <div v-if="preview" class="conclusion-banner" :class="preview.accepted ? 'ok' : 'bad'" data-testid="preview-conclusion">
        <strong>{{ preview.decision }}：</strong>{{ preview.summary }}
      </div>

      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr><th>诊断编号</th><th>设备</th><th>关联告警</th><th>诊断时间</th><th>当班</th><th>状态</th><th>证据</th><th>值班员</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="c in cases" :key="String(c.id)" :data-testid="`diagnosis-row-${c.id}`" :data-status="c.status">
              <td>{{ c['诊断编号'] }}</td>
              <td>{{ c['设备编号'] }}</td>
              <td>{{ c['关联告警'] || '—' }}</td>
              <td>{{ c['诊断时间'] }}</td>
              <td>{{ c['班次'] || '—' }}</td>
              <td><span class="badge" :class="statusClass(c.status)" data-testid="diagnosis-status">{{ c.status }}</span></td>
              <td>
                <span v-if="c.conclusion" class="badge" :class="c.conclusion.accepted ? 'ok' : 'bad'">
                  {{ c.conclusion.decision }} {{ c.conclusion.valid_decrease_count }}/{{ c.conclusion.required_valid_count }}
                </span>
                <span v-else class="muted">—</span>
              </td>
              <td>{{ c['值班员'] || '—' }}</td>
              <td class="row-actions">
                <button class="link" :data-testid="`diagnosis-detail-${c.id}`" type="button" @click="openDetail(c)">查看诊断详情</button>
              </td>
            </tr>
            <tr v-if="!cases.length"><td colspan="9" class="empty-state">暂无诊断单，选择设备后发起试算。</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 4. 重新取样通知 -->
    <section class="panel" data-testid="notices-panel">
      <h3>④ 重新取样通知（维修人员待办）</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr><th>通知编号</th><th>诊断编号</th><th>设备</th><th>环节</th><th>缺失证据</th><th>状态</th><th>通知时间</th></tr></thead>
          <tbody>
            <tr v-for="n in notices" :key="String(n.id)">
              <td>{{ n['通知编号'] }}</td>
              <td>{{ n['诊断编号'] }}</td>
              <td>{{ n['设备编号'] }}</td>
              <td>{{ n['办理环节'] }}</td>
              <td>{{ n['缺失证据'] }}</td>
              <td><span class="badge warn">{{ n['状态'] }}</span></td>
              <td>{{ n['通知时间'] }}</td>
            </tr>
            <tr v-if="!notices.length"><td colspan="7" class="empty-state">暂无重新取样通知。</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 更正弹窗 -->
    <div v-if="showCorrection" class="modal-backdrop" data-testid="correction-modal">
      <form class="modal" @submit.prevent="submitCorrection">
        <h3>更正油样 {{ correctionTarget?.['油样编号'] }} 的采样信息</h3>
        <p class="hint">更正后，待签诊断办理签发与新发起诊断都会按更正后的日期重新复算。</p>
        <label class="create-field"><span>采样日期</span>
          <input v-model="correctionForm['采样日期']" data-testid="correct-date" type="date" required />
        </label>
        <button class="link quick-fill" type="button" @click="fillEight">快速填入 8 天前（{{ daysAgoIso(8) }}）</button>
        <label class="create-field"><span>粘度数值</span>
          <input v-model="correctionForm['粘度数值']" data-testid="correct-viscosity" />
        </label>
        <label class="create-field"><span>粘度单位（cSt / mm²/s / 厘斯）</span>
          <input v-model="correctionForm['粘度单位']" data-testid="correct-unit" placeholder="cSt" />
        </label>
        <label class="create-field"><span>更正原因</span>
          <input v-model="correctionForm.reason" data-testid="correct-reason" placeholder="如：采样日期登记错误" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCorrection = false">取消</button>
          <button class="btn primary" data-testid="correct-submit" type="submit" :disabled="correctionSaving">
            {{ correctionSaving ? '提交中…' : '确认更正并留痕' }}
          </button>
        </div>
      </form>
    </div>

    <!-- 诊断详情弹窗 -->
    <div v-if="showDetail && detail" class="modal-backdrop detail-backdrop" data-testid="diagnosis-detail-modal">
      <div class="modal wide" data-testid="detail-body">
        <header class="detail-head">
          <div>
            <h3>诊断详情 {{ detail['诊断编号'] }}
              <span class="badge" :class="statusClass(detail.status)" data-testid="detail-status">{{ detail.status }}</span>
            </h3>
            <p class="hint">设备 {{ detail['设备编号'] }} · {{ detail['设备名称'] || '' }}（{{ detail['设备类型'] }}）
              ｜ 诊断时间 {{ detail['诊断时间'] }} ｜ 当班 {{ detail['班次'] || '—' }}
              ｜ 关联告警 {{ detail['关联告警'] || '无' }}</p>
          </div>
          <button class="btn ghost" type="button" @click="showDetail = false">关闭</button>
        </header>

        <div v-if="detail.alarm_snapshot || detail['告警快照']" class="alarm-card" data-testid="alarm-card">
          <strong>关联告警：</strong>
          {{ (detail['告警快照'] || detail.alarm_snapshot)['告警编号'] || detail['关联告警'] }}
          <span v-if="(detail['告警快照'] || detail.alarm_snapshot)['告警级别']">
            ｜级别：{{ (detail['告警快照'] || detail.alarm_snapshot)['告警级别'] }}
          </span>
          <span v-if="(detail['告警快照'] || detail.alarm_snapshot)['触发条件']">
            ｜{{ (detail['告警快照'] || detail.alarm_snapshot)['触发条件'] }}
          </span>
        </div>

        <div class="detail-actions" data-testid="detail-actions">
          <button v-if="detail.status === '试算'" class="btn primary" data-testid="detail-accept"
                  type="button" :disabled="detailBusy" @click="detailAction('accept')">核对受理（交值班员待签）</button>
          <button v-if="detail.status === '待签'" class="btn primary" data-testid="detail-sign"
                  type="button" :disabled="detailBusy" @click="detailAction('sign')">值班员办理签发（按最新数据复算）</button>
          <button v-if="detail.status === '待重新取样'" class="btn" data-testid="detail-resample"
                  type="button" :disabled="detailBusy" @click="detailAction('resample')">再次通知重新取样</button>
          <span v-if="detail.status === '已签发'" class="badge ok">已于 {{ detail.signed_at }} 由 {{ detail.signed_by }} 签发</span>
        </div>
        <p v-if="detailActionMessage" class="banner" data-testid="action-message">{{ detailActionMessage }}</p>

        <template v-if="conclusion">
          <div class="conclusion-banner big" :class="conclusion.accepted ? 'ok' : 'bad'" data-testid="acceptance-conclusion">
            <h4>{{ conclusion.title }}</h4>
            <p>{{ conclusion.summary }}</p>
            <p class="muted">阈值 {{ conclusion.required_valid_count }} 份 ｜ 复算有效
              {{ conclusion.valid_decrease_count }} 份 ｜ 共登记 {{ conclusion.total_samples }} 份 ｜
              结论生成时间 {{ conclusion.generated_at }}</p>
          </div>

          <h4 class="block-title">当班合规样例（时效、粘度值与单位、下降方向全部合规）</h4>
          <div class="table-scroll" data-testid="compliant-samples">
            <table class="data-table">
              <thead><tr><th>油样编号</th><th>采样日</th><th>诊断日</th><th>采样天数</th><th>粘度(cSt)</th><th>单位</th><th>复算算式</th></tr></thead>
              <tbody>
                <tr v-for="a in conclusion.compliant_samples" :key="String(a.id)">
                  <td>{{ a['油样编号'] }}</td><td>{{ a['采样日'] }}</td><td>{{ a['诊断日期'] }}</td>
                  <td>{{ a['采样天数'] }}</td><td>{{ a['粘度cSt'] }}</td><td>{{ a['归一单位'] }}</td>
                  <td class="calc">{{ a['复算算式'] }}</td>
                </tr>
                <tr v-if="!conclusion.compliant_samples.length">
                  <td colspan="7" class="empty-state">当前没有当班合规样例：现有油样均未同时满足时效与粘度条件，需重新取样。</td>
                </tr>
              </tbody>
            </table>
          </div>

          <h4 class="block-title">全部油样逐项复算（依据显示的样品与日期，可原样重算）</h4>
          <div class="table-scroll" data-testid="recompute-block">
            <table class="data-table">
              <thead><tr><th>油样编号</th><th>采样日期</th><th>天数</th><th>粘度/单位</th><th>逐项检查</th><th>判定</th></tr></thead>
              <tbody>
                <tr v-for="a in conclusion.all_samples" :key="String(a.id)" :class="{ 'row-invalid': !a['合规'] }">
                  <td>{{ a['油样编号'] }}</td>
                  <td>{{ a['采样日期'] }}<div class="muted small">{{ a['采样日'] }}</div></td>
                  <td>{{ a['采样天数'] ?? '—' }}</td>
                  <td>{{ a['粘度数值'] }} {{ a['粘度单位'] || '' }}<div class="muted small">归一：{{ a['粘度cSt'] ?? '无效' }} {{ a['归一单位'] || '单位无效' }}</div></td>
                  <td class="chips">
                    <span v-for="(v, k) in a['检查项']" :key="k" class="chip" :class="checkClass(v)">{{ k }}：{{ checkText(v) }}</span>
                  </td>
                  <td>
                    <span class="badge" :class="a['合规'] ? 'ok' : 'bad'">{{ a['采信角色'] }}</span>
                    <div v-for="reason in a['排除原因']" :key="reason" class="reason">· {{ reason }}</div>
                    <div class="calc small">{{ a['复算算式'] }}</div>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <h4 class="block-title">规则与复算公式</h4>
          <div class="recompute-box">
            <p><strong>规则：</strong>{{ conclusion.rule['规则编号'] || conclusion.rule.rule_id }}
              ｜设备类型「{{ conclusion.rule['设备类型'] || '未限定' }}」｜
              粘度范围 [{{ conclusion.rule['粘度下限'] ?? '—' }}, {{ conclusion.rule['粘度上限'] ?? '∞' }}] cSt
              ｜有效期 {{ conclusion.rule['采样有效期天数'] }} 天（上限 {{ conclusion.rule['有效期上限'] }}）
              ｜证据阈值 {{ conclusion.rule['证据阈值'] }} 份</p>
            <p><strong>公式：</strong><code>{{ conclusion.recompute.formula }}</code></p>
            <p><strong>复算结果：</strong>{{ conclusion.recompute.result }}</p>
          </div>

          <h4 class="block-title">正式诊断规则对采信结论的消费（粘度下降是否计入模型证据）</h4>
          <div class="model-evidence" :class="modelEvidence?.viscosity_decrease_counted ? 'ok' : 'bad'" data-testid="model-evidence">
            <p><strong>判定：</strong>{{ modelEvidence?.model_evidence_decision || detail.model_evidence?.model_evidence_decision }}</p>
            <p>{{ modelEvidence?.reason || detail.model_evidence?.reason }}</p>
            <ul v-if="evidenceItems.length">
              <li v-for="item in evidenceItems" :key="item['油样编号']">
                {{ item['油样编号'] }}：{{ item['复算算式'] }}
              </li>
            </ul>
          </div>

          <div v-if="detail.resample_notice" class="notice-card" data-testid="resample-notice">
            <h4>重新取样通知 {{ detail.resample_notice['通知编号'] }}</h4>
            <p>{{ detail.resample_notice['原因'] }}</p>
            <p><strong>缺失证据：</strong>{{ detail.resample_notice['缺失证据'] }}</p>
            <p><strong>处置要求：</strong>{{ detail.resample_notice['处置要求'] }}</p>
            <p class="muted">通知对象：{{ detail.resample_notice['通知对象'] }} ｜ 时间：{{ detail.resample_notice['通知时间'] }} ｜ 状态：{{ detail.resample_notice['状态'] }}</p>
          </div>

          <h4 class="block-title">办理时间线</h4>
          <ol class="timeline-events">
            <li v-for="(ev, i) in detail.events || []" :key="i">
              <span class="event-at">{{ ev.at }}</span>
              <span class="event-name">{{ ev.event }}</span>
              <span class="event-detail">{{ ev.detail }}</span>
              <span v-if="ev.actor" class="event-actor">（{{ ev.actor }}）</span>
            </li>
          </ol>
        </template>
      </div>
    </div>

    <!-- 剧情演练轨迹弹窗 -->
    <div v-if="showTrace" class="modal-backdrop" data-testid="script-trace-modal">
      <div class="modal wide">
        <header class="detail-head">
          <div><h3>S11 剧情标准办理轨迹</h3>
            <p class="hint">日期口径：今天 {{ traceDates.today }}；6 天前 {{ traceDates.minus_6 }}；
              8 天前 {{ traceDates.minus_8 }}；9 天前 {{ traceDates.minus_9 }}；规则有效期 {{ traceDates.validity_days }} 天。</p>
          </div>
          <button class="btn ghost" type="button" @click="showTrace = false">关闭</button>
        </header>
        <div class="trace-list" data-testid="script-trace">
          <details v-for="(step, i) in trace || []" :key="i" open>
            <summary>{{ step.step }}</summary>
            <pre class="trace-json">{{ pretty(step) }}</pre>
          </details>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import { listEntries } from '@/api/backend-service'
import { centerApi, daysAgoIso, nowDateTimeLocal, type AnyRow, type EvidenceConclusion } from '@/api/center'

const busy = ref(false)
const ruleSaving = ref(false)
const correctionSaving = ref(false)
const detailBusy = ref(false)
const pageMessage = ref('')

const devices = ref<AnyRow[]>([])
const samples = ref<AnyRow[]>([])
const cases = ref<AnyRow[]>([])
const rules = ref<{ rule: AnyRow; config: AnyRow }[]>([])
const notices = ref<AnyRow[]>([])

const ruleForm = reactive({
  equipment_type: '',
  viscosity_min: '40',
  viscosity_max: '100',
  validity_days: 7,
  evidence_threshold: 1,
  operator: '值班员甲',
})

const trialForm = reactive({
  device_code: '',
  alarm_ref: '',
  diagnosis_time: nowDateTimeLocal(),
  operator: '值班员甲',
})

const preview = ref<EvidenceConclusion | null>(null)

const showCorrection = ref(false)
const correctionTarget = ref<AnyRow | null>(null)
const correctionForm = reactive<Record<string, string>>({
  采样日期: '',
  粘度数值: '',
  粘度单位: '',
  reason: '',
})

const showDetail = ref(false)
const detail = ref<AnyRow | null>(null)
const detailActionMessage = ref('')

const showTrace = ref(false)
const trace = ref<AnyRow[] | null>(null)
const traceDates = ref<Record<string, string>>({})

const deviceTypes = computed(() => {
  const set = new Set<string>()
  devices.value.forEach((d) => {
    if (d['设备类型']) set.add(String(d['设备类型']))
  })
  rules.value.forEach((r) => {
    if (r.config?.['设备类型']) set.add(String(r.config['设备类型']))
  })
  return [...set]
})

const conclusion = computed<EvidenceConclusion | null>(() => {
  const c = detail.value?.conclusion ?? detail.value?.latest_conclusion
  return (c as EvidenceConclusion) || null
})

const modelEvidence = computed<AnyRow | null>(() => detail.value?.model_evidence || conclusion.value?.model_evidence || null)

const evidenceItems = computed<AnyRow[]>(() => modelEvidence.value?.evidence_items || conclusion.value?.valid_samples || [])

function countStatus(status: string): number {
  return cases.value.filter((c) => c.status === status).length
}

function errMessage(error: unknown): string {
  return error instanceof Error ? error.message : '操作失败'
}

function statusClass(status?: string): string {
  if (status === '已签发' || status === '已确认' || status === '采信' || status === '白班') return 'ok'
  if (status === '待签' || status === '待确认' || status === '草稿' || status === '试算') return 'warn'
  if (status === '待重新取样' || status === '已撤回' || status === '不予采信') return 'bad'
  return 'muted-badge'
}

function checkText(value: unknown): string {
  if (value === true) return '通过'
  if (value === false) return '不通过'
  return '未判定'
}

function checkClass(value: unknown): string {
  if (value === true) return 'ok'
  if (value === false) return 'bad'
  return 'muted'
}

function pretty(value: unknown): string {
  return JSON.stringify(value, null, 2)
}

async function reloadAll(): Promise<void> {
  const [devicePage, samplePage, casePage, rulePage, noticePage] = await Promise.all([
    listEntries('device').catch(() => ({ items: [], total: 0 })),
    listEntries('lubrication').catch(() => ({ items: [], total: 0 })),
    listEntries('diagnosis').catch(() => ({ items: [], total: 0 })),
    centerApi.listRules().catch(() => ({ items: [], total: 0 })),
    centerApi.listNotices().catch(() => ({ items: [], total: 0 })),
  ])
  devices.value = devicePage.items as AnyRow[]
  samples.value = samplePage.items as AnyRow[]
  cases.value = casePage.items as AnyRow[]
  rules.value = rulePage.items
  notices.value = noticePage.items
}

async function submitRule(): Promise<void> {
  ruleSaving.value = true
  pageMessage.value = ''
  try {
    const result = await centerApi.configureRule({
      equipment_type: ruleForm.equipment_type,
      viscosity_min: Number(ruleForm.viscosity_min),
      viscosity_max: ruleForm.viscosity_max === '' ? null : Number(ruleForm.viscosity_max),
      validity_days: Number(ruleForm.validity_days),
      evidence_threshold: Number(ruleForm.evidence_threshold),
      operator: ruleForm.operator,
    })
    if (!result.ok) throw new Error(result.message)
    pageMessage.value = result.message
    await reloadAll()
  } catch (error) {
    pageMessage.value = errMessage(error)
  } finally {
    ruleSaving.value = false
  }
}

async function previewEvidence(): Promise<void> {
  pageMessage.value = ''
  try {
    if (!trialForm.device_code) throw new Error('请先选择设备')
    preview.value = await centerApi.evidence({
      device: trialForm.device_code,
      diagnosis_time: trialForm.diagnosis_time,
    })
  } catch (error) {
    pageMessage.value = errMessage(error)
  }
}

async function submitTrial(): Promise<void> {
  busy.value = true
  pageMessage.value = ''
  try {
    const result = await centerApi.createTrial({
      设备编号: trialForm.device_code,
      关联告警: trialForm.alarm_ref,
      diagnosis_time: trialForm.diagnosis_time,
      operator: trialForm.operator,
    })
    if (!result.ok || !result.diagnosis) throw new Error(result.message)
    pageMessage.value = result.message
    preview.value = result.conclusion || null
    await reloadAll()
    await openDetail(result.diagnosis)
  } catch (error) {
    pageMessage.value = errMessage(error)
  } finally {
    busy.value = false
  }
}

function openCorrection(row: AnyRow): void {
  correctionTarget.value = row
  correctionForm['采样日期'] = String(row['采样日期'] ?? '')
  correctionForm['粘度数值'] = String(row['粘度数值'] ?? '')
  correctionForm['粘度单位'] = String(row['粘度单位'] ?? '')
  correctionForm.reason = ''
  showCorrection.value = true
}

function fillEight(): void {
  correctionForm['采样日期'] = daysAgoIso(8)
}

async function submitCorrection(): Promise<void> {
  if (!correctionTarget.value) return
  correctionSaving.value = true
  try {
    const result = await centerApi.correctSample(correctionTarget.value.id, {
      采样日期: correctionForm['采样日期'],
      粘度数值: correctionForm['粘度数值'],
      粘度单位: correctionForm['粘度单位'],
      reason: correctionForm.reason,
      operator: trialForm.operator || '值班员',
    })
    if (!result.ok) throw new Error(result.message)
    showCorrection.value = false
    pageMessage.value = result.message
    await reloadAll()
    if (showDetail.value && detail.value) await refreshDetail()
  } catch (error) {
    pageMessage.value = errMessage(error)
  } finally {
    correctionSaving.value = false
  }
}

async function openDetail(row: AnyRow): Promise<void> {
  detail.value = row
  detailActionMessage.value = ''
  showDetail.value = true
  try {
    const fresh = await centerApi.conclusion(row.id)
    detail.value = fresh.diagnosis
  } catch {
    // 列表行已含完整结论快照，接口失败时仍可展示
  }
}

async function refreshDetail(): Promise<void> {
  if (!detail.value) return
  const fresh = await centerApi.conclusion(detail.value.id)
  detail.value = fresh.diagnosis
}

async function detailAction(kind: 'accept' | 'sign' | 'resample'): Promise<void> {
  if (!detail.value) return
  detailBusy.value = true
  detailActionMessage.value = ''
  try {
    const actor = trialForm.operator || '值班员'
    const result =
      kind === 'accept'
        ? await centerApi.acceptCase(detail.value.id, actor)
        : kind === 'sign'
          ? await centerApi.signCase(detail.value.id, actor)
          : await centerApi.resampleCase(detail.value.id, '值班员在详情中发起重新取样')
    detailActionMessage.value = result.message
    detail.value = result.diagnosis
    await reloadAll()
  } catch (error) {
    detailActionMessage.value = errMessage(error)
  } finally {
    detailBusy.value = false
  }
}

async function resetScenario(): Promise<void> {
  busy.value = true
  pageMessage.value = ''
  try {
    const result = await centerApi.s11Reset()
    pageMessage.value = result.message
    preview.value = null
    await reloadAll()
  } catch (error) {
    pageMessage.value = errMessage(error)
  } finally {
    busy.value = false
  }
}

async function runScript(): Promise<void> {
  busy.value = true
  pageMessage.value = ''
  try {
    const result = await centerApi.s11Script()
    trace.value = result.result.trace
    traceDates.value = result.result.dates || {}
    showTrace.value = true
    pageMessage.value = result.message
    await reloadAll()
  } catch (error) {
    pageMessage.value = errMessage(error)
  } finally {
    busy.value = false
  }
}

onMounted(reloadAll)
</script>

<style scoped>
.center-page { padding-bottom: 40px; }
.panel { background: #fff; border: 1px solid var(--border, #e4e7ec); border-radius: 10px; padding: 14px 16px; margin-bottom: 16px; }
.panel h3 { margin: 0 0 10px; font-size: 15px; }
.hint { color: var(--muted, #667085); font-size: 12px; line-height: 1.7; margin: 8px 0; }
.hint code { background: #f2f4f7; padding: 1px 5px; border-radius: 4px; }
.rule-form, .trial-form { margin: 0 0 10px; }
.rule-form label, .trial-form label { min-width: 150px; }
.banner { border-radius: 8px; padding: 10px 12px; font-size: 13px; margin: 8px 0 12px; background: #eff8ff; border: 1px solid #b2ddff; color: #175cd3; }
.badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; white-space: nowrap; }
.badge.ok { background: #ecfdf3; color: #027a48; border: 1px solid #abefc6; }
.badge.bad { background: #fef3f2; color: #b42318; border: 1px solid #fecdca; }
.badge.warn { background: #fffaeb; color: #b54708; border: 1px solid #fedf89; }
.muted-badge { background: #f2f4f7; color: #475467; border: 1px solid #e4e7ec; }
.muted { color: var(--muted, #667085); }
.small { font-size: 11px; }
.calc { max-width: 320px; font-size: 12px; color: #475467; line-height: 1.5; }
.chips { display: flex; flex-wrap: wrap; gap: 4px; max-width: 260px; }
.chip { font-size: 11px; padding: 1px 6px; border-radius: 4px; border: 1px solid #e4e7ec; background: #f9fafb; color: #475467; }
.chip.ok { background: #ecfdf3; border-color: #abefc6; color: #027a48; }
.chip.bad { background: #fef3f2; border-color: #fecdca; color: #b42318; }
.row-invalid { background: #fffcfc; }
.reason { color: #b42318; font-size: 12px; margin-top: 2px; line-height: 1.5; }
.conclusion-banner { border-radius: 10px; padding: 12px 14px; font-size: 13px; line-height: 1.7; border: 1px solid; margin: 10px 0; }
.conclusion-banner.ok { background: #ecfdf3; border-color: #abefc6; color: #067647; }
.conclusion-banner.bad { background: #fef3f2; border-color: #fecdca; color: #b42318; }
.conclusion-banner.big h4 { margin: 0 0 6px; font-size: 15px; }
.conclusion-banner.big p { margin: 4px 0; }
.block-title { font-size: 14px; margin: 16px 0 8px; border-left: 3px solid var(--brand, #1f6feb); padding-left: 8px; }
.recompute-box { background: #f9fafb; border: 1px solid #e4e7ec; border-radius: 8px; padding: 10px 12px; font-size: 12.5px; line-height: 1.8; }
.recompute-box code { background: #eef2ff; padding: 2px 6px; border-radius: 4px; color: #3538cd; word-break: break-all; }
.model-evidence { border-radius: 8px; padding: 10px 12px; font-size: 13px; line-height: 1.7; border: 1px solid; margin-bottom: 12px; }
.model-evidence.ok { background: #ecfdf3; border-color: #abefc6; color: #067647; }
.model-evidence.bad { background: #fef3f2; border-color: #fecdca; color: #b42318; }
.model-evidence ul { margin: 6px 0 0; padding-left: 18px; }
.notice-card { background: #fffaeb; border: 1px solid #fedf89; border-radius: 8px; padding: 10px 14px; font-size: 13px; line-height: 1.7; margin: 12px 0; }
.notice-card h4 { margin: 0 0 6px; color: #b54708; }
.timeline-events { list-style: none; margin: 0; padding: 0; }
.timeline-events li { display: grid; grid-template-columns: 150px 130px 1fr auto; gap: 8px; padding: 8px 0; border-bottom: 1px solid #f0f2f5; font-size: 12.5px; align-items: baseline; }
.event-at { color: #98a2b3; }
.event-name { font-weight: 600; color: #344054; }
.event-detail { color: #475467; line-height: 1.6; }
.event-actor { color: #98a2b3; }
.detail-backdrop { z-index: 30; }
.modal.wide { width: min(1080px, 100%); max-height: 92vh; }
.detail-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }
.detail-head h3 { margin: 0; font-size: 17px; }
.alarm-card { background: #f0f5ff; border: 1px solid #c7d7fe; border-radius: 8px; padding: 8px 12px; font-size: 13px; margin: 10px 0; }
.detail-actions { display: flex; gap: 10px; align-items: center; margin: 10px 0; flex-wrap: wrap; }
.quick-fill { font-size: 12px; margin: -4px 0 8px; }
.trace-list details { border: 1px solid #e4e7ec; border-radius: 8px; margin-bottom: 8px; background: #fcfcfd; }
.trace-list summary { cursor: pointer; padding: 8px 12px; font-size: 13px; font-weight: 600; }
.trace-json { margin: 0; padding: 10px 12px; background: #1e293b; color: #e2e8f0; border-radius: 0 0 8px 8px; font-size: 11.5px; line-height: 1.5; max-height: 360px; overflow: auto; white-space: pre-wrap; word-break: break-all; }
@media (max-width: 900px) {
  .timeline-events li { grid-template-columns: 1fr; gap: 2px; }
}
</style>
