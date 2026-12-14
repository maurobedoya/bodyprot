const KEY_NAME = 'bodyprot.subqKey'

/** The user's own SubQ API key lives only in this browser (sent as X-SubQ-Key). */
export const apiKey = {
  get: () => localStorage.getItem(KEY_NAME) || sessionStorage.getItem(KEY_NAME) || '',
  remembered: () => !!localStorage.getItem(KEY_NAME),
  set: (key: string, remember: boolean) => {
    localStorage.removeItem(KEY_NAME)
    sessionStorage.removeItem(KEY_NAME)
    if (!key.trim()) return
    ;(remember ? localStorage : sessionStorage).setItem(KEY_NAME, key.trim())
  },
  clear: () => {
    localStorage.removeItem(KEY_NAME)
    sessionStorage.removeItem(KEY_NAME)
  },
}

function f(url: string, init: RequestInit = {}, key?: string) {
  const headers = new Headers(init.headers)
  const k = key ?? apiKey.get()
  if (k) headers.set('X-SubQ-Key', k)
  return fetch(url, { ...init, headers })
}

export type Health = {
  ok: boolean
  subq_configured: boolean
  key_source: 'browser' | 'server' | null
  server_key: boolean
  model: string
}

export type SubsetStatus = {
  papers: number
  downloaded: number
  ready: boolean
  parsed: boolean
  tokens_est: number
  pages?: number
}

export type DemoJob = {
  running: boolean
  phase: 'idle' | 'starting' | 'download' | 'parse' | 'done' | 'error'
  subset?: 'default' | 'full'
  done?: number
  total?: number
  current?: string | null
  failed?: Array<{ id: string; title: string; error: string }>
  error?: string
  papers?: number
  token_count?: number
}

export type DemoStatus = {
  available: boolean
  id?: string
  number?: number
  name?: string
  short?: string
  protein_group?: string
  description?: string
  context_window_tokens?: number
  has_results?: boolean
  results?: {
    findings: number
    papers?: number
    tokens?: number
    label?: string
    verified?: number
    proteins?: number
    protein_group?: string
  } | null
  job: DemoJob
  subsets?: { default: SubsetStatus; full: SubsetStatus }
}

export class ApiError extends Error {
  status: number
  detail: unknown
  constructor(status: number, message: string, detail: unknown) {
    super(message)
    this.status = status
    this.detail = detail
  }
}

export type Finding = {
  protein: { name: string; gene: string; uniprot: string; family: string }
  species: string
  organ: string
  tissue: string
  cell_type: string
  subcellular: string
  evidence_type: string
  expression_level: string
  quote: string
  source: { doi: string; title: string; year: number | null; page: number | null }
  confidence: string
  quote_verified: boolean
}

export type ExtractionResult = {
  protein_group: string
  findings: Finding[]
  properties: Array<Record<string, unknown>>
  reconciliation: {
    consensus: Array<{ description: string; supporting_papers: number; dois: string[] }>
    contradictions: Array<{ description: string; quotes: string[]; dois: string[] }>
    gaps: Array<{ description: string }>
  }
  paper_count: number
  token_count: number
  model: string
  cached: boolean
  cached_label?: string | null
  run_id?: string | null
  /** problems worth showing: a batch skipped, an answer cut off */
  notes?: string[]
  mode: string
  /** the mapping agent's trace (terms, scout table, plan, requests, log) */
  agent?: AgentState & { terms?: TermSet; strategy?: string }
}

/* ---- protein search (HGNC + UniProt) and the mapping agent ---- */

export type Member = {
  symbol: string
  display: string
  name: string
  uniprot: string
  synonyms: string[]
  group: string
  enabled: boolean
}

export type TermSet = {
  query: string
  label: string
  kind: 'protein' | 'family' | 'custom'
  source: string
  members: Member[]
  notes: string[]
}

export type Suggestion = { kind: 'protein' | 'family'; id: string; label: string; detail: string; count: number }

export type AgentStrategy = 'auto' | 'per_protein' | 'single'

export type AgentRequest = {
  id: number
  title: string
  members: string[]
  focus: string
  why: string
  expected: number | null
  status: 'queued' | 'waiting' | 'running' | 'done' | 'cut' | 'failed' | 'cancelled'
  findings: number
  output_chars: number
  reasoning_chars: number
  started: number | null
  finished: number | null
  note: string
  round: number
}

export type AgentState = {
  stage: 'scouting' | 'planning' | 'extracting' | 'reviewing' | 'merging' | 'reconciling' | 'done'
  log: Array<{ t: number; text: string; kind: 'info' | 'warn' }>
  requests: AgentRequest[]
  scout: Array<{ symbol: string; display: string; group: string; papers: number; mentions: number; names: string[] }>
}

export type TokenUsage = {
  prompt_tokens: number
  cached_tokens: number
  completion_tokens: number
  reasoning_tokens: number
  total_tokens: number
  cost_usd: number
}

export type UsageRow = TokenUsage & {
  ts: number
  session: string
  kind: string
  model: string
  seconds: number | null
  key_source: string | null
}

export type UsageSummary = {
  session_id: string
  prices: {
    input_per_m: number
    cached_input_per_m: number
    output_per_m: number
    currency: string
    source: string
    note: string
  }
  session: TokenUsage & { requests: number }
  all_time: TokenUsage & { requests: number }
  requests: UsageRow[]
  console_url: string
}

export type UploadJob = {
  upload_id: string
  base_papers?: number
  phase: 'receiving' | 'parsing' | 'indexing' | 'done' | 'error' | 'cancelled'
  received: number
  done: number
  total: number
  failed: Array<{ file: string; error: string }>
  current: string | null
  corpus: CorpusState | null
  error: string | null
  elapsed: number
  window_tokens: number
}

export type LibraryFolder = { name: string; runs: number }
export type LibraryRun = {
  run_id: string
  folder: string
  protein_group: string
  created: number
  model: string
  paper_count: number
  token_count: number
  findings: number
  seconds: number
  usage: TokenUsage & { requests: number }
  parent: string | null
  papers: Array<{ doi: string; title: string; file: string; tokens: number }>
  asks: { count: number; cost_usd: number }
  total_cost_usd: number
}
export type LibraryOverview = {
  config: { root: string; resolved: string; default: string }
  folders: LibraryFolder[]
  runs: LibraryRun[]
  error: string | null
}
export type OpenedRun = {
  meta: LibraryRun
  result: ExtractionResult
  corpus: CorpusState
  asks: Array<{ ts: number; question: string; answer: string; usage: TokenUsage | null }>
}

export type ExtractJob = {
  job_id: string
  phase:
    | 'reading'
    | 'reasoning'
    | 'writing'
    | 'verifying'
    | 'reconciling'
    | 'scouting'
    | 'planning'
    | 'extracting'
    | 'reviewing'
    | 'done'
    | 'error'
    | 'cancelled'
  saved?: LibraryRun | null
  agent?: AgentState | null
  /** corpora over one request are mapped in batches (1 = a single request) */
  batch?: number
  batches?: number
  batches_done?: number
  batch_papers?: number
  batch_tokens?: number
  batch_pages?: number
  findings_so_far?: number
  est_cost?: number
  notes?: string[]
  elapsed: number
  papers: number
  pages?: number
  tokens: number
  output_chars: number
  reasoning_chars: number
  error: string | null
  result?: ExtractionResult
}

export type CorpusState = {
  corpus_id: string
  papers: Array<{ doi: string; title: string; year?: number | null; page_count: number; tokens?: number }>
  token_count: number
  source: string
}

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const text = await res.text()
    let detail: unknown = text
    let message = text || res.statusText
    try {
      detail = JSON.parse(text).detail
      if (typeof detail === 'string') message = detail
      else if (detail && typeof detail === 'object' && 'message' in detail) message = String((detail as { message: unknown }).message)
    } catch {
      /* plain text */
    }
    throw new ApiError(res.status, message, detail)
  }
  return res.json() as Promise<T>
}

export const api = {
  health: () => f('/api/health').then((r) => json<Health>(r)),
  verifyKey: (key?: string) =>
    f('/api/settings/verify-key', { method: 'POST' }, key).then((r) => json<{ ok: boolean; source: string | null; message: string }>(r)),
  demoList: () => f('/api/demo/list').then((r) => json<{ demos: DemoStatus[] }>(r)),
  demoStatus: (demo?: string) =>
    f(`/api/demo/status${demo ? `?id=${encodeURIComponent(demo)}` : ''}`).then((r) => json<DemoStatus>(r)),
  downloadDemo: (subset: 'default' | 'full' = 'default', demo?: string) =>
    f('/api/demo/download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ subset, demo }),
    }).then((r) => json<DemoJob>(r)),
  loadDemo: (subset: 'default' | 'full' = 'default', demo?: string) =>
    f('/api/corpus/demo', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ subset, demo }),
    }).then((r) => json<CorpusState>(r)),
  upload: async (files: FileList) => {
    const body = new FormData()
    Array.from(files).forEach((f) => body.append('files', f))
    return json<CorpusState>(await f('/api/corpus/upload', { method: 'POST', body }))
  },
  extract: (
    protein_group: string,
    corpus_id?: string,
    opts?: { use_cache?: boolean; force_live?: boolean; demo_cached?: boolean; demo?: string },
  ) =>
    f('/api/extract', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        protein_group,
        corpus_id,
        use_cache: opts?.use_cache ?? true,
        force_live: opts?.force_live ?? false,
        demo_cached: opts?.demo_cached ?? false,
        demo: opts?.demo,
      }),
    }).then((r) => json<ExtractionResult>(r)),
  heatmap: (runId: string) =>
    f(`/api/results/${runId}/heatmap`).then((r) => json<Record<string, { count: number; proteins: string[] }>>(r)),
  organ: (runId: string, organId: string) =>
    f(`/api/results/${runId}/organ/${organId}`).then((r) => json<{ organ: string; findings: Finding[] }>(r)),
  structure: (gene: string) => f(`/api/structures/${encodeURIComponent(gene)}`).then((r) => json<Record<string, unknown>>(r)),
  structurePdbUrl: (gene: string) => `/api/structures/${encodeURIComponent(gene)}/pdb`,
  compare: (protein_group: string) =>
    f('/api/compare', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ protein_group, use_cache: true }),
    }).then((r) => json<Record<string, unknown>>(r)),
  chat: async (message: string, corpus_id?: string, run_id?: string | null) => {
    const res = await f('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message, corpus_id, run_id: run_id || undefined }),
    })
    return json<{ answer: string; corpus_id?: string; cached_fallback?: boolean; usage?: TokenUsage | null }>(res)
  },
  uploadCreate: (protein_group: string, base_run?: string | null) =>
    f('/api/corpus/uploads', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ protein_group, base_run: base_run || undefined }),
    }).then((r) => json<UploadJob>(r)),
  uploadCancel: (id: string) => f(`/api/corpus/uploads/${id}/cancel`, { method: 'POST' }).then((r) => json<UploadJob>(r)),
  uploadFiles: async (id: string, files: File[]) => {
    const body = new FormData()
    files.forEach((file) => body.append('files', file, file.name))
    return json<UploadJob>(await f(`/api/corpus/uploads/${id}/files`, { method: 'POST', body }))
  },
  uploadParse: (id: string) => f(`/api/corpus/uploads/${id}/parse`, { method: 'POST' }).then((r) => json<UploadJob>(r)),
  uploadStatus: (id: string) => f(`/api/corpus/uploads/${id}`).then((r) => json<UploadJob>(r)),
  fitCorpus: (corpusId: string) => f(`/api/corpus/${corpusId}/fit`, { method: 'POST' }).then((r) => json<CorpusState>(r)),
  extractJob: (
    protein_group: string,
    corpus_id: string,
    opts: {
      folder?: string
      parent?: string | null
      copyPdfs?: boolean
      terms?: TermSet | null
      strategy?: AgentStrategy
      maxRequests?: number
      concurrency?: number
      review?: boolean
    } = {},
  ) =>
    f('/api/extract/jobs', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        protein_group,
        corpus_id,
        folder: opts.folder,
        parent: opts.parent || undefined,
        copy_pdfs: !!opts.copyPdfs,
        terms: opts.terms || undefined,
        strategy: opts.strategy,
        max_requests: opts.maxRequests,
        concurrency: opts.concurrency,
        review: opts.review,
      }),
    }).then((r) => json<ExtractJob>(r)),
  suggest: (q: string, signal?: AbortSignal) =>
    f(`/api/terms/suggest?q=${encodeURIComponent(q)}`, { signal }).then((r) => json<Suggestion[]>(r)),
  resolveTerms: (query: string, pick?: string | null) =>
    f('/api/terms/resolve', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query, pick: pick || undefined }),
    }).then((r) => json<TermSet>(r)),
  member: (symbol: string) => f(`/api/terms/member/${encodeURIComponent(symbol)}`).then((r) => json<Member>(r)),
  cancelExtractJob: (id: string) => f(`/api/extract/jobs/${id}/cancel`, { method: 'POST' }).then((r) => json<ExtractJob>(r)),
  library: (folder?: string) =>
    f(`/api/library${folder ? `?folder=${encodeURIComponent(folder)}` : ''}`).then((r) => json<LibraryOverview>(r)),
  setLibraryRoot: (root: string) =>
    f('/api/library/root', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ root }) }).then((r) =>
      json<LibraryOverview['config']>(r),
    ),
  createFolder: (name: string) =>
    f('/api/library/folders', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name }) }).then((r) =>
      json<{ folders: LibraryFolder[] }>(r),
    ),
  openRun: (id: string) => f(`/api/library/runs/${id}/open`, { method: 'POST' }).then((r) => json<OpenedRun>(r)),
  moveRun: (id: string, folder: string) =>
    f(`/api/library/runs/${id}/move`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: folder }) }).then(
      (r) => json<LibraryRun>(r),
    ),
  deleteRun: (id: string) => f(`/api/library/runs/${id}`, { method: 'DELETE' }).then((r) => json<{ ok: boolean }>(r)),
  extractJobStatus: (id: string) => f(`/api/extract/jobs/${id}`).then((r) => json<ExtractJob>(r)),
  usage: () => f('/api/usage').then((r) => json<UsageSummary>(r)),
  clearUsage: () => f('/api/usage', { method: 'DELETE' }).then((r) => json<UsageSummary>(r)),
}
