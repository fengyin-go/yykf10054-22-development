/** 润滑时效证据与诊断办理中心的接口封装。 */
import { request } from './client'

export type AnyRow = Record<string, any>

export interface ActionLike {
  ok: boolean
  message: string
  entry?: AnyRow | null
}

export interface RuleConfigResponse extends ActionLike {
  rule?: AnyRow | null
}

export interface EvidenceConclusion {
  accepted: boolean
  decision: string
  title: string
  summary: string
  shift: string
  诊断日期: string
  device: AnyRow
  rule: AnyRow
  evidence_threshold: number
  required_valid_count: number
  valid_decrease_count: number
  total_samples: number
  valid_samples: AnyRow[]
  compliant_samples: AnyRow[]
  excluded_samples: AnyRow[]
  all_samples: AnyRow[]
  basis: string[]
  recompute: {
    formula: string
    inputs: Record<string, unknown>
    per_sample: AnyRow[]
    result: string
  }
  generated_at?: string
  model_evidence?: AnyRow
}

export interface TrialResponse {
  ok: boolean
  message: string
  diagnosis: AnyRow
  entry?: AnyRow
  conclusion?: EvidenceConclusion
}

export interface CaseActionResponse {
  ok: boolean
  message: string
  diagnosis: AnyRow
  entry?: AnyRow
  conclusion?: EvidenceConclusion
  model_evidence?: AnyRow
  notice?: AnyRow | null
  signed?: boolean
  signable?: boolean
}

async function readJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init)
  if (!response.ok) {
    throw new Error(`接口返回 ${response.status}，数据未更新`)
  }
  return (await response.json()) as T
}

function postJson<T>(path: string, body: Record<string, unknown>): Promise<T> {
  return readJson<T>(path, { method: 'POST', body: JSON.stringify(body) })
}

export const centerApi = {
  evidence(params: Record<string, string>): Promise<EvidenceConclusion> {
    const query = new URLSearchParams(params).toString()
    return readJson<EvidenceConclusion>(`/api/lubrication/evidence?${query}`)
  },

  configureRule(body: Record<string, unknown>): Promise<RuleConfigResponse> {
    return postJson<RuleConfigResponse>('/api/lubrication/rule-config', body)
  },

  listRules(): Promise<{ items: { rule: AnyRow; config: AnyRow }[]; total: number }> {
    return readJson(`/api/lubrication/rules`)
  },

  correctSample(sampleId: number, body: Record<string, unknown>): Promise<ActionLike> {
    return postJson<ActionLike>(`/api/lubrication/samples/${sampleId}/correct`, body)
  },

  createTrial(body: Record<string, unknown>): Promise<TrialResponse> {
    return postJson<TrialResponse>('/api/diagnosis/trials', body)
  },

  acceptCase(caseId: number, actor?: string): Promise<CaseActionResponse> {
    return postJson<CaseActionResponse>(`/api/diagnosis/${caseId}/accept`, { actor })
  },

  signCase(caseId: number, actor?: string): Promise<CaseActionResponse> {
    return postJson<CaseActionResponse>(`/api/diagnosis/${caseId}/sign`, { actor })
  },

  resampleCase(caseId: number, reason?: string): Promise<CaseActionResponse> {
    return postJson<CaseActionResponse>(`/api/diagnosis/${caseId}/resample`, { reason })
  },

  conclusion(caseId: number): Promise<{
    diagnosis: AnyRow
    conclusion: EvidenceConclusion
    model_evidence: AnyRow
    compliant_samples: AnyRow[]
  }> {
    return readJson(`/api/diagnosis/${caseId}/conclusion`)
  },

  listNotices(): Promise<{ items: AnyRow[]; total: number }> {
    return readJson('/api/resample-requests')
  },

  s11Reset(): Promise<{ ok: boolean; message: string; fixture: AnyRow }> {
    return postJson('/api/scenario/s11-reset', {})
  },

  s11Script(): Promise<{ ok: boolean; message: string; result: { dates: Record<string, string>; trace: AnyRow[] } }> {
    return postJson('/api/scenario/s11-script', {})
  },
}

/** 把 Date 格式化为 datetime-local 输入框需要的本地时间。 */
export function nowDateTimeLocal(): string {
  const d = new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/** 相对今天 n 天的 YYYY-MM-DD（本地时区）。 */
export function daysAgoIso(n: number): string {
  const d = new Date()
  d.setDate(d.getDate() - n)
  const pad = (x: number) => String(x).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}
