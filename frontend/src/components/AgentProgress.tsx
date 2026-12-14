import type { AgentRequest, ExtractJob } from '../api'

/** Live view of the mapping agent: its stage, the full-corpus reads it planned, and what it decided. */

const STAGES = [
  ['scouting', 'Scout'],
  ['planning', 'Plan'],
  ['extracting', 'Read'],
  ['reviewing', 'Review'],
  ['merging', 'Merge'],
  ['reconciling', 'Reconcile'],
] as const

const fmtK = (n: number) =>
  n >= 1_000_000 ? `${(n / 1_000_000).toFixed(2)}M` : n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k` : `${n}`
const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`

export function AgentProgress({ job, elapsed }: { job: ExtractJob; elapsed: number }) {
  const a = job.agent
  if (!a) return null
  const stageIdx = STAGES.findIndex(([k]) => k === a.stage)
  const reqs = a.requests
  const done = reqs.filter((r) => r.status === 'done' || r.status === 'cut' || r.status === 'failed').length
  const found = reqs.reduce((n, r) => n + r.findings, 0)
  const read = reqs.filter((r) => r.status === 'done' || r.status === 'cut').length
  const head =
    a.stage === 'scouting'
      ? 'Scouting the papers for every name of every protein'
      : a.stage === 'planning'
        ? 'Planning the full-corpus reads'
        : a.stage === 'extracting'
          ? `Savant is reading the whole corpus · ${done} of ${reqs.length} reads done`
          : a.stage === 'reviewing'
            ? 'Reviewing the answers'
            : a.stage === 'merging'
              ? 'Merging, removing duplicates and checking every quote'
              : a.stage === 'reconciling'
                ? 'Reconciling all reads: consensus, contradictions, gaps'
                : 'Done'
  const now = Date.now() / 1000

  return (
    <div className="run-panel agent-panel">
      <div className="run-head">
        <span className="spinner" />
        <b>{head}</b>
        <span className="run-clock mono">{clock(elapsed)}</span>
      </div>
      <div className="run-steps">
        {STAGES.map(([k, label], i) => (
          <span key={k} className={i < stageIdx ? 'done' : i === stageIdx ? 'now' : ''}>
            {label}
          </span>
        ))}
      </div>

      {reqs.length > 0 && (
        <div className="agent-reqs">
          <div className="agent-reqs-head xs">
            <b>
              {reqs.length} full-corpus read{reqs.length > 1 ? 's' : ''}
              {found ? <span className="muted"> · {found} localizations so far</span> : null}
            </b>
            <span className="muted">
              Corpus: {job.papers} papers{job.pages ? ` · ${job.pages.toLocaleString()} pages` : ''} · {fmtK(job.tokens)} tokens. Every
              read covers all of it.
            </span>
            {read > 0 && job.pages ? (
              <span className="muted">
                Read so far: {read} {read === 1 ? 'read' : 'reads'} × {job.pages.toLocaleString()} pages ={' '}
                <b className="ink">{(read * job.pages).toLocaleString()} pages</b>
              </span>
            ) : null}
          </div>
          {reqs.map((r) => (
            <ReqRow key={r.id} r={r} now={now} />
          ))}
        </div>
      )}

      {a.log.length > 0 && (
        <ol className="agent-log xs">
          {a.log.slice(-7).map((l, i) => (
            <li key={`${l.t}-${i}`} className={l.kind === 'warn' ? 'warn-line' : ''}>
              {l.text}
            </li>
          ))}
        </ol>
      )}
      <div className="muted xs">
        Each read sends every paper to Savant; a read usually takes 5 to 15 minutes. You can leave this page open.
      </div>
    </div>
  )
}

function ReqRow({ r, now }: { r: AgentRequest; now: number }) {
  const secs = r.started ? (r.finished ?? now) - r.started : 0
  const state =
    r.status === 'running'
      ? r.output_chars
        ? `writing · ~${fmtK(Math.round(r.output_chars / 4))} tokens`
        : 'reading & reasoning'
      : r.status === 'done'
        ? `${r.findings} localizations`
        : r.status === 'cut'
          ? `${r.findings} · answer cut`
          : r.status === 'failed'
            ? 'failed'
            : r.status === 'cancelled'
              ? 'cancelled'
              : r.status === 'waiting'
                ? 'waiting for Savant capacity'
                : 'queued'
  return (
    <div className={`agent-req ${r.status} ${r.round > 1 ? 'followup' : ''}`} title={[r.why, r.note].filter(Boolean).join(' · ') || undefined}>
      <i className="dot" />
      <span className="mono xs req-id">{String(r.id).padStart(2, '0')}</span>
      <span className="req-title ellipsis">{r.title}</span>
      <span className="req-state xs muted">{state}</span>
      <span className="req-time xs mono muted">{r.started ? clock(secs) : ''}</span>
    </div>
  )
}
