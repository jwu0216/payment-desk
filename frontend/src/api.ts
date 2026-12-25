// Every request to the Python API goes through this file.

export type CaseSummary = {
  id: number
  type: string
  status: string
  amount_cents: number
  date: string
}

export type PaymentRecord = {
  payment_id: string
  reference: string
  customer_id: string
  amount_cents: number
  date: string
}

export type BankRecord = {
  bank_id: string
  reference: string
  amount_cents: number
  date: string
  description: string
}

export type CaseEvent = {
  action: string
  actor: string
  note: string
  created_at: string
}

export type CaseDetail = CaseSummary & {
  rule: string | null
  reason: string | null
  payments: PaymentRecord[]
  bank_lines: BankRecord[]
  events: CaseEvent[]
}

export type Candidate = {
  case_id: number
  record_id: string
  reference: string
  amount_cents: number
  date: string
}

export type ImportSummary = {
  import_id: number
  status: 'loaded' | 'refused'
  row_count: number
  errors: { row_number: number | null; column: string | null; problem: string }[]
}

export type RunSummary = {
  automatic: number
  spot_checks: number
  suggested: number
  unmatched_payments: number
  unmatched_bank_lines: number
  returned_payments: number
}

export type Summary = {
  results: {
    side: 'company' | 'bank'
    result: 'automatic' | 'reviewed' | 'duplicate' | 'money_out' | 'closed' | 'waiting'
    records: number
    amount_cents: number
  }[]
  open_cases: { type: string; cases: number; amount_cents: number; oldest: string }[]
  spot_checks: { checked: number; wrong: number; waiting: number }
}

/** How this copy of the app is set up. In the demo, names and notes are fixed. */
export type Settings = {
  demo: boolean
  reviewer: string | null
  notes: Record<string, string[]>
}

// A plain link to this address downloads the Excel file.
export const EXPORT_URL = '/api/reports/export'

export type Decision = 'approve' | 'reject' | 'resolve'

async function send(path: string, options?: RequestInit): Promise<Response> {
  try {
    return await fetch(`/api${path}`, options)
  } catch {
    throw new Error('The server did not answer. Is it running?')
  }
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await send(path, options)
  const body = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = body?.detail
    throw new Error(
      typeof detail === 'string' ? detail : `The server refused this (${response.status}).`,
    )
  }
  return body as T
}

function post<T>(path: string, body: object): Promise<T> {
  return request(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

export function getSettings(): Promise<Settings> {
  return request('/settings')
}

export function getCases(filters: URLSearchParams): Promise<{ total: number; cases: CaseSummary[] }> {
  return request(`/cases?${filters}`)
}

/** The next open case with these filters. After the last one, start again. */
export async function findNextCase(
  id: number,
  filters: URLSearchParams,
): Promise<CaseSummary | undefined> {
  const query = new URLSearchParams(filters)
  query.set('limit', '1')
  const first = (await getCases(query)).cases[0]
  query.set('after', String(id))
  return (await getCases(query)).cases[0] ?? first
}

export function getCase(id: string): Promise<CaseDetail> {
  return request(`/cases/${id}`)
}

export function getCandidates(id: number): Promise<Candidate[]> {
  return request(`/cases/${id}/candidates`)
}

export function decide(id: number, decision: Decision, reviewer: string, note: string) {
  return post<CaseDetail>(`/cases/${id}/decision`, { decision, reviewer, note })
}

export function link(id: number, caseIds: number[], reviewer: string, note: string) {
  return post<CaseDetail>(`/cases/${id}/link`, { case_ids: caseIds, reviewer, note })
}

export function getSummary(): Promise<Summary> {
  return request('/reports/summary')
}

export function runRules(): Promise<RunSummary> {
  return request('/runs', { method: 'POST' })
}

export async function importFile(kind: 'company' | 'bank', file: File): Promise<ImportSummary> {
  const form = new FormData()
  form.append('kind', kind)
  form.append('file', file)
  const response = await send('/imports', { method: 'POST', body: form })
  const body = await response.json().catch(() => null)
  // A refused file is a normal answer here: it lists the rows to fix.
  if (body?.status) return body
  throw new Error(body?.detail ?? `The server refused this (${response.status}).`)
}
