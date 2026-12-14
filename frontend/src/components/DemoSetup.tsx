import { useCallback, useEffect, useState } from 'react'
import { api, type DemoStatus } from '../api'

type Props = {
  busy: boolean
  hasKey: boolean
  onOpen: (demo?: string) => void
  onView: (demo?: string) => void
  onKey: () => void
}

const PICK = 'bodyprot-demo'


const fmtTokens = (n?: number) => (n ? `${(n / 1_000_000).toFixed(1)}M` : '—')

/** Landing card: pick a demo, view its bundled analyzed map at once, or optionally download its papers (with progress). */
export function DemoSetup({ busy, hasKey, onOpen, onView, onKey }: Props) {
  const [demos, setDemos] = useState<DemoStatus[] | null>(null)
  const [pick, setPick] = useState<string | null>(() => localStorage.getItem(PICK))
  const [err, setErr] = useState<string | null>(null)

  const refresh = useCallback(
    () =>
      api
        .demoList()
        .then((l) => {
          setDemos(l.demos)
          setErr(null)
          return l
        })
        .catch((e) => {
          setErr(e instanceof Error ? e.message : String(e))
          return null
        }),
    [],
  )

  useEffect(() => {
    refresh()
  }, [refresh])

  const st = demos?.find((d) => d.id === pick) ?? demos?.[0] ?? null
  const id = st?.id
  const choose = (d: string) => {
    setPick(d)
    localStorage.setItem(PICK, d)
  }

  const running = !!st?.job.running
  const anyRunning = !!demos?.some((d) => d.job.running)
  useEffect(() => {
    if (!anyRunning) return
    const timer = setInterval(refresh, 1000)
    return () => clearInterval(timer)
  }, [anyRunning, refresh])

  const start = (subset: 'default' | 'full') =>
    api
      .downloadDemo(subset, id)
      .then(() => refresh())
      .catch((e) => setErr(e instanceof Error ? e.message : String(e)))

  if (err && !st) return <p className="error">Backend not reachable: {err}</p>
  if (!demos) return <p className="status">Checking demo corpora…</p>
  if (!st || !st.available || !st.subsets) return <p className="error">No demo manifest.json in the demo folder of this checkout.</p>

  const def = st.subsets.default
  const full = st.subsets.full
  const job = st.job
  const ready = def.ready
  const pct = job.total ? Math.round(((job.done ?? 0) / job.total) * 100) : 0
  const phaseLabel =
    job.phase === 'download'
      ? `Downloading PDFs from PMC Open Access… ${job.done}/${job.total}`
      : job.phase === 'parse'
        ? `Extracting text with page markers… ${job.done}/${job.total}`
        : 'Starting…'
  const failed = job.failed ?? []

  const res = st.results
  const sizeGb = def.tokens_est ? Math.max(0.1, (def.papers * 4.1) / 1000).toFixed(1) : null

  return (
    <div className="demo-card glass">
      {demos.length > 1 && (
        <div className="demo-pick" role="tablist" aria-label="Demo">
          {demos.map((d) => (
            <button
              key={d.id}
              role="tab"
              aria-selected={d.id === id}
              className={d.id === id ? 'on' : ''}
              onClick={() => choose(d.id!)}
            >
              <span className="eyebrow">Demo {d.number}</span>
              <b>{d.short}</b>
              <span className="muted xs mono">
                {d.subsets?.default.papers} papers
                {d.results ? ` · ${d.results.findings} localizations` : ''}
              </span>
            </button>
          ))}
        </div>
      )}
      <div className="row">
        <div className="eyebrow">{demos.length > 1 ? `Demo ${st.number}` : 'Demo corpus'}</div>
        <span className="muted xs mono">
          {def.papers} papers{def.pages ? ` · ${def.pages.toLocaleString()} pages` : ''} · ~{fmtTokens(def.tokens_est)} tokens
        </span>
      </div>
      <div className="demo-title">{st.name}</div>
      {st.description && <p className="muted xs">{st.description}</p>}

      <div className="demo-options">
        <section className="demo-option">
          <div className="eyebrow">Instant</div>
          <b>View the analyzed map</b>
          <p className="muted xs">
            {res
              ? `${res.findings} localizations${res.proteins ? ` of ${res.proteins} proteins` : ''} from ${res.papers ?? def.papers} papers, each with its quote and page. Nothing to download, no key needed.`
              : 'No analyzed map is bundled with this demo yet.'}
          </p>
          <button className="btn primary small" disabled={!res || busy || running} onClick={() => onView(id)}>
            {busy ? 'Loading…' : 'View map'}
          </button>
        </section>

        <section className="demo-option">
          <div className="eyebrow">Optional</div>
          <b>Download the {def.papers} papers</b>
          {ready ? (
            <p className="muted xs">
              {def.downloaded}/{def.papers} PDFs on disk{def.parsed ? ', text extracted' : ''}. Evidence pages, Ask and
              live Savant runs use them.
            </p>
          ) : running ? (
            <>
              <div className="progress">
                <i style={{ width: `${pct}%` }} />
              </div>
              <p className="muted xs">{phaseLabel}</p>
              {job.current && job.phase === 'download' && <p className="muted xs ellipsis">{job.current}</p>}
            </>
          ) : (
            <p className="muted xs">
              {def.downloaded > 0
                ? `${def.downloaded}/${def.papers} already here; the rest will be fetched.`
                : `Open-access PDFs from PubMed Central${sizeGb ? `, about ${sizeGb} GB` : ''}. Saved to demo/${id}/pdfs on this machine only.`}{' '}
              Needed to open the cited pages, Ask questions, or re-run Savant.
            </p>
          )}
          {ready ? (
            <button className="btn ghost small" disabled={busy || running} onClick={() => onOpen(id)}>
              {busy ? 'Loading…' : 'Open with papers'}
            </button>
          ) : (
            !running && (
              <button className="btn ghost small" onClick={() => start('default')}>
                Download papers
              </button>
            )
          )}
          {job.phase === 'error' && <div className="error xs">Download failed: {job.error}</div>}
          {failed.length > 0 && !running && (
            <div className="error xs">
              {failed.length} paper{failed.length > 1 ? 's' : ''} could not be downloaded.{' '}
              <button className="linkish" onClick={() => start(job.subset ?? 'default')}>
                Retry
              </button>
            </div>
          )}
        </section>
      </div>

      <p className="muted xs">
        {hasKey ? 'SubQ key set: live extraction and Ask are enabled. ' : 'Live Savant runs and Ask need your SubQ API key. '}
        <button className="linkish" onClick={onKey}>
          {hasKey ? 'Manage key' : 'Add API key'}
        </button>
      </p>

      {ready && full.papers > def.papers && !full.ready && !running && (
        <p className="muted xs">
          Also available: the full set of {full.papers} papers (~{fmtTokens(full.tokens_est)} tokens, over the 4M window; for
          benchmarking).{' '}
          <button className="linkish" onClick={() => start('full')}>
            Download the other {full.papers - full.downloaded}
          </button>
        </p>
      )}
    </div>
  )
}
