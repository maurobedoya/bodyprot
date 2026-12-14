import { useEffect, useRef, useState, type DragEvent, type FormEvent } from 'react'
import { ApiError, api, type CorpusState, type ExtractJob, type ExtractionResult, type LibraryRun, type TermSet, type UploadJob } from '../api'
import { AgentProgress } from './AgentProgress'
import { DEFAULT_AGENT, ProteinSearch, type AgentSettings } from './ProteinSearch'

/**
 * The main path on the start page: 1) what to map, 2) which papers (folder or PDFs),
 * 3) upload + parse with progress, 4) live Savant extraction with a timer.
 */

const WINDOW = 4_000_000
const BATCH_FILES = 20
const BATCH_BYTES = 40 * 1024 * 1024

type Stage = 'idle' | 'uploading' | 'parsing' | 'ready' | 'extracting' | 'error'

const fmtMB = (b: number) => `${(b / 1024 / 1024).toFixed(b > 100 * 1024 * 1024 ? 0 : 1)} MB`
const fmtTok = (n: number) => (n >= 1_000_000 ? `${(n / 1_000_000).toFixed(2)}M` : n >= 1000 ? `${Math.round(n / 1000)}k` : `${n}`)
export function fmtClock(s: number) {
  const m = Math.floor(s / 60)
  const r = Math.floor(s % 60)
  return `${m}:${String(r).padStart(2, '0')}`
}
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e))
class CancelledErr extends Error {}
const NEW_FOLDER = '__new__'
/** the mapping run in progress, so a reload or a dropped connection can pick it up again */
const ACTIVE_JOB = 'bodyprot-active-job'
type ActiveJob = { job_id: string; corpus: CorpusState; started: number }
const RECONNECT_FOR = 20 * 60 * 1000 // keep retrying a lost connection this long before giving up

/* -------- folder drag & drop: walk directories with the File and Directory Entries API -------- */

type Entry = {
  isFile: boolean
  isDirectory: boolean
  file?: (cb: (f: File) => void, err: (e: unknown) => void) => void
  createReader?: () => { readEntries: (cb: (e: Entry[]) => void, err: (e: unknown) => void) => void }
}

async function walk(entry: Entry, out: File[]) {
  if (entry.isFile && entry.file) {
    const file = await new Promise<File>((res, rej) => entry.file!(res, rej))
    out.push(file)
  } else if (entry.isDirectory && entry.createReader) {
    const reader = entry.createReader()
    // readEntries returns at most ~100 entries per call: keep reading until empty
    for (;;) {
      const batch = await new Promise<Entry[]>((res, rej) => reader.readEntries(res, rej))
      if (!batch.length) break
      for (const e of batch) await walk(e, out)
    }
  }
}

async function filesFromDrop(e: DragEvent) {
  const out: File[] = []
  const items = Array.from(e.dataTransfer.items || [])
  const entries = items
    .map((i) => (i as DataTransferItem & { webkitGetAsEntry?: () => Entry | null }).webkitGetAsEntry?.())
    .filter(Boolean) as Entry[]
  if (entries.length) for (const en of entries) await walk(en, out)
  else out.push(...Array.from(e.dataTransfer.files))
  return out
}

const onlyPdfs = (files: File[]) => files.filter((f) => f.name.toLowerCase().endsWith('.pdf'))

/* ------------------------------------------------------------------ component */

export function MapFlow({
  proteinGroup,
  setProteinGroup,
  hasKey,
  onKey,
  onResult,
  baseRun,
  onClearBase,
}: {
  proteinGroup: string
  setProteinGroup: (v: string) => void
  hasKey: boolean
  onKey: () => void
  onResult: (r: ExtractionResult, c: CorpusState, saved: LibraryRun | null) => void
  /** a saved run to extend: new PDFs are merged with its papers and Savant runs again */
  baseRun?: LibraryRun | null
  onClearBase?: () => void
}) {
  const [files, setFiles] = useState<File[]>([])
  const [stage, setStage] = useState<Stage>('idle')
  const [error, setErrorState] = useState<{ text: string; at: number } | null>(() => {
    try {
      return JSON.parse(localStorage.getItem('bodyprot-last-error') || 'null')
    } catch {
      return null
    }
  })
  const setError = (text: string | null) => {
    const v = text ? { text, at: Date.now() } : null
    setErrorState(v)
    if (v && !text!.startsWith('Cancelled')) localStorage.setItem('bodyprot-last-error', JSON.stringify(v))
    else localStorage.removeItem('bodyprot-last-error')
  }
  const [sentBytes, setSentBytes] = useState(0)
  const [upload, setUpload] = useState<UploadJob | null>(null)
  const [corpus, setCorpus] = useState<CorpusState | null>(null)
  const [job, setJob] = useState<ExtractJob | null>(null)
  const [tick, setTick] = useState(0)
  const [drag, setDrag] = useState(false)
  const folderInput = useRef<HTMLInputElement>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const startedAt = useRef<number>(0)
  const cancelled = useRef(false)
  const uploadId = useRef<string | null>(null)
  const jobId = useRef<string | null>(null)
  const [folders, setFolders] = useState<string[]>(['General'])
  const [folder, setFolder] = useState(baseRun?.folder ?? 'General')
  const [copyPdfs, setCopyPdfs] = useState(false)
  const pagesOf = (c: CorpusState) => c.papers.reduce((n, p) => n + (p.page_count || 0), 0)
  const [newFolder, setNewFolder] = useState('')
  const [libRoot, setLibRoot] = useState('')
  const [terms, setTerms] = useState<TermSet | null>(null)
  const [agent, setAgentState] = useState<AgentSettings>(() => {
    try {
      return { ...DEFAULT_AGENT, ...JSON.parse(localStorage.getItem('bodyprot-agent') || '{}') }
    } catch {
      return DEFAULT_AGENT
    }
  })
  const setAgent = (a: AgentSettings) => {
    setAgentState(a)
    localStorage.setItem('bodyprot-agent', JSON.stringify(a))
  }
  // the map is named after the resolved search (TREK-1 for "kcnk2"), else what was typed
  const label = (terms?.label || proteinGroup).trim()
  const [offline, setOffline] = useState<number | null>(null) // since when the backend can't be reached

  useEffect(() => {
    api
      .library()
      .then((o) => {
        setFolders(o.folders.map((x) => x.name))
        setLibRoot(o.config.root)
      })
      .catch(() => {})
  }, [])
  useEffect(() => {
    if (baseRun) {
      setFolder(baseRun.folder)
      setProteinGroup(baseRun.protein_group)
    }
  }, [baseRun, setProteinGroup])
  const saveFolder = folder === NEW_FOLDER ? newFolder.trim() || 'General' : folder

  const totalBytes = files.reduce((a, f) => a + f.size, 0)
  const busy = stage === 'uploading' || stage === 'parsing' || stage === 'extracting'

  // local clock so the timer moves every second even between polls
  useEffect(() => {
    if (!busy) return
    const id = setInterval(() => setTick((t) => t + 1), 1000)
    return () => clearInterval(id)
  }, [busy])
  const elapsed = busy ? (Date.now() - startedAt.current) / 1000 : 0
  void tick

  function pick(list: FileList | File[] | null) {
    const pdfs = onlyPdfs(Array.from(list || []))
    setError(pdfs.length ? null : 'No PDF files found in that selection.')
    setFiles(pdfs)
    setStage('idle')
    setUpload(null)
    setCorpus(null)
    setJob(null)
  }

  async function onDrop(e: DragEvent) {
    e.preventDefault()
    setDrag(false)
    pick(await filesFromDrop(e))
  }

  /** Poll until done. A dropped connection ("Failed to fetch", a proxy 502) does not end the run: the job keeps
   *  going on the server, so keep retrying with a growing delay and show that the connection is being restored. */
  async function poll<T>(fn: () => Promise<T>, done: (x: T) => boolean, each: (x: T) => void, ms = 1000) {
    let lostSince: number | null = null
    let wait = ms
    for (;;) {
      if (cancelled.current) throw new CancelledErr()
      let x: T
      try {
        x = await fn()
      } catch (e) {
        const transient = !(e instanceof ApiError) || e.status >= 500
        if (!transient) throw e
        lostSince = lostSince ?? Date.now()
        setOffline(lostSince)
        if (Date.now() - lostSince > RECONNECT_FOR)
          throw new Error(
            `Lost the connection to BodyProt for ${Math.round(RECONNECT_FOR / 60000)} minutes (${errText(e)}). The run may still finish on the server: look for it in History.`,
          )
        wait = Math.min(wait * 1.6, 15000)
        await new Promise((r) => setTimeout(r, wait))
        continue
      }
      if (lostSince) {
        lostSince = null
        wait = ms
        setOffline(null)
      }
      each(x)
      if (done(x)) return x
      await new Promise((r) => setTimeout(r, ms))
    }
  }

  /** Follow a mapping job to its end (also used to reattach after a reload). */
  async function follow(id: string, c: CorpusState) {
    jobId.current = id
    let fin: ExtractJob
    try {
      fin = await poll(
        () => api.extractJobStatus(id),
        (x) => x.phase === 'done' || x.phase === 'error' || x.phase === 'cancelled',
        setJob,
        1500,
      )
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) {
        localStorage.removeItem(ACTIVE_JOB)
        throw new Error('The BodyProt backend restarted while mapping, so this run stopped. Please start it again.')
      }
      throw e
    }
    localStorage.removeItem(ACTIVE_JOB)
    if (fin.phase === 'cancelled') throw new CancelledErr()
    if (fin.phase === 'error' || !fin.result) throw new Error(fin.error || 'Extraction failed')
    onResult(fin.result, c, fin.saved ?? null)
  }

  // a run was going when the page was closed or reloaded: show it again
  useEffect(() => {
    let saved: ActiveJob | null = null
    try {
      saved = JSON.parse(localStorage.getItem(ACTIVE_JOB) || 'null')
    } catch {
      saved = null
    }
    if (!saved?.job_id) return
    const s = saved
    cancelled.current = false
    startedAt.current = s.started
    setCorpus(s.corpus)
    setStage('extracting')
    follow(s.job_id, s.corpus).catch(failed)
  }, [])

  async function uploadAndParse() {
    setError(null)
    startedAt.current = Date.now()
    setStage('uploading')
    setSentBytes(0)
    const up = await api.uploadCreate(proteinGroup, baseRun?.run_id)
    uploadId.current = up.upload_id
    setUpload(up)
    let batch: File[] = []
    let batchBytes = 0
    let sent = 0
    const flush = async () => {
      if (cancelled.current) throw new CancelledErr()
      if (!batch.length) return
      setUpload(await api.uploadFiles(up.upload_id, batch))
      sent += batchBytes
      setSentBytes(sent)
      batch = []
      batchBytes = 0
    }
    for (const file of files) {
      if (batch.length >= BATCH_FILES || batchBytes + file.size > BATCH_BYTES) await flush()
      batch.push(file)
      batchBytes += file.size
    }
    await flush()
    setStage('parsing')
    await api.uploadParse(up.upload_id)
    const fin = await poll(
      () => api.uploadStatus(up.upload_id),
      (j) => j.phase === 'done' || j.phase === 'error' || j.phase === 'cancelled',
      setUpload,
      700,
    )
    if (fin.phase === 'cancelled') throw new CancelledErr()
    if (fin.phase === 'error' || !fin.corpus) throw new Error(fin.error || 'Parsing failed')
    setCorpus(fin.corpus)
    return fin.corpus
  }

  async function extract(c: CorpusState) {
    if (!hasKey) {
      setStage('ready')
      onKey()
      return
    }
    setStage('extracting')
    startedAt.current = Date.now()
    const useTerms = terms && terms.members.some((m) => m.enabled) ? terms : terms?.kind === 'custom' ? terms : null
    const j = await api.extractJob(label, c.corpus_id, {
      folder: saveFolder,
      parent: baseRun?.run_id,
      copyPdfs,
      terms: useTerms,
      strategy: agent.strategy,
      maxRequests: agent.maxRequests,
      concurrency: agent.concurrency,
      review: agent.review,
    })
    jobId.current = j.job_id
    setJob(j)
    localStorage.setItem(ACTIVE_JOB, JSON.stringify({ job_id: j.job_id, corpus: c, started: startedAt.current } satisfies ActiveJob))
    await follow(j.job_id, c)
  }

  async function run(e?: FormEvent) {
    e?.preventDefault()
    if (!proteinGroup.trim() || !files.length || busy) return
    cancelled.current = false
    uploadId.current = null
    jobId.current = null
    try {
      const c = corpus ?? (await uploadAndParse())
      await extract(c) // over one request: the backend splits it into batches by itself
    } catch (err) {
      failed(err)
    }
  }

  function failed(err: unknown) {
    setOffline(null)
    if (!(err instanceof Error && err.message.startsWith('Lost the connection'))) localStorage.removeItem(ACTIVE_JOB)
    if (err instanceof CancelledErr || cancelled.current) {
      setStage('idle')
      setCorpus(null)
      setUpload(null)
      setJob(null)
      setError('Cancelled. Nothing was saved.')
      return
    }
    setStage('error')
    setError(err instanceof ApiError || err instanceof Error ? errText(err) : String(err))
  }

  /** Stop at any stage: uploads stop, parsing stops, and the request to Savant is closed. */
  async function cancel() {
    cancelled.current = true
    try {
      if (jobId.current) await api.cancelExtractJob(jobId.current)
      else if (uploadId.current) await api.uploadCancel(uploadId.current)
    } catch {
      /* already finished */
    }
  }

  async function fit() {
    if (!corpus) return
    try {
      cancelled.current = false
      jobId.current = null
      const c = await api.fitCorpus(corpus.corpus_id)
      setCorpus(c)
      await extract(c)
    } catch (err) {
      failed(err)
    }
  }

  const tooBig = !!corpus && corpus.token_count > WINDOW - 50_000
  const uploadPct = totalBytes ? Math.round((sentBytes / totalBytes) * 100) : 0
  const parsePct = upload?.total ? Math.round((upload.done / upload.total) * 100) : 0
  const ready = !!proteinGroup.trim() && files.length > 0

  const phaseText: Record<ExtractJob['phase'], string> = {
    reading: 'Sending the papers to Savant',
    reasoning: 'Savant is reading and reasoning over every paper',
    writing: 'Savant is writing the localizations',
    verifying: 'Checking every quote against the PDFs',
    reconciling: 'Reconciling the findings of all batches',
    scouting: 'Scouting the papers',
    planning: 'Planning the reads',
    extracting: 'Savant is reading every paper',
    reviewing: 'Reviewing the answers',
    done: 'Done',
    error: 'Failed',
    cancelled: 'Cancelled',
  }

  return (
    <form className="map-flow glass" onSubmit={run}>
      {baseRun && (
        <div className="flow-note base-run">
          <b>
            Adding PDFs to “{baseRun.protein_group}” · {baseRun.paper_count} {baseRun.paper_count === 1 ? 'paper' : 'papers'} ·{' '}
            {new Date(baseRun.created * 1000).toLocaleDateString()}
          </b>
          <span className="muted xs">
            New PDFs are merged with the saved papers (already-read text is reused, duplicates are skipped) and Savant maps the
            whole set again. The new run is saved next to the old one in “{baseRun.folder}”.
          </span>
          {!busy && onClearBase && (
            <button type="button" className="linkish xs" onClick={onClearBase}>
              start a new search instead
            </button>
          )}
        </div>
      )}
      {/* 1 ─ what */}
      <div className="flow-step">
        <div className="flow-num">01</div>
        <div className="flow-body">
          <label htmlFor="protein-search" className="flow-label">
            Protein or protein family to map
          </label>
          <ProteinSearch
            query={proteinGroup}
            setQuery={setProteinGroup}
            terms={terms}
            setTerms={setTerms}
            agent={agent}
            setAgent={setAgent}
            disabled={busy}
          />
        </div>
      </div>

      {/* 2 ─ papers */}
      <div className="flow-step">
        <div className="flow-num">02</div>
        <div className="flow-body">
          <div className="flow-label">Your papers (PDF)</div>
          <div
            className={`drop ${drag ? 'over' : ''} ${files.length ? 'has' : ''}`}
            onDragOver={(e) => {
              e.preventDefault()
              setDrag(true)
            }}
            onDragLeave={() => setDrag(false)}
            onDrop={onDrop}
          >
            {files.length ? (
              <>
                <div className="drop-title">
                  {files.length} PDF{files.length > 1 ? 's' : ''} selected <span className="muted">· {fmtMB(totalBytes)}</span>
                </div>
                <div className="muted xs ellipsis">
                  {files
                    .slice(0, 3)
                    .map((f) => f.name)
                    .join(' · ')}
                  {files.length > 3 ? ` · +${files.length - 3} more` : ''}
                </div>
              </>
            ) : (
              <>
                <div className="drop-title">Drop a folder or PDF files here</div>
                <div className="muted xs">Subfolders are included. Only .pdf files are used.</div>
              </>
            )}
            <div className="actions">
              <button type="button" className="btn small" disabled={busy} onClick={() => folderInput.current?.click()}>
                Choose folder
              </button>
              <button type="button" className="btn small ghost" disabled={busy} onClick={() => fileInput.current?.click()}>
                Choose PDFs
              </button>
              {files.length > 0 && !busy && (
                <button type="button" className="linkish xs" onClick={() => pick([])}>
                  clear
                </button>
              )}
            </div>
            <input
              ref={folderInput}
              type="file"
              hidden
              multiple
              {...({ webkitdirectory: '', directory: '' } as Record<string, string>)}
              onChange={(e) => pick(e.target.files)}
            />
            <input ref={fileInput} type="file" hidden multiple accept="application/pdf,.pdf" onChange={(e) => pick(e.target.files)} />
          </div>
        </div>
      </div>

      {/* where it is saved */}
      <div className="flow-save">
        <label className="muted xs" htmlFor="save-folder">
          Save the result in
        </label>
        <select id="save-folder" value={folder} onChange={(e) => setFolder(e.target.value)} disabled={busy || !!baseRun}>
          {[...new Set([...folders, folder === NEW_FOLDER ? 'General' : folder])].map((x) => (
            <option key={x} value={x}>
              {x}
            </option>
          ))}
          <option value={NEW_FOLDER}>+ New folder…</option>
        </select>
        {folder === NEW_FOLDER && (
          <input className="folder-name" value={newFolder} onChange={(e) => setNewFolder(e.target.value)} placeholder="Folder name" disabled={busy} />
        )}
        <label className="copy-pdfs muted xs" title="Off: the saved run keeps the papers' text and points at your PDFs where they are. On: a copy of every PDF goes into the library too.">
          <input type="checkbox" checked={copyPdfs} onChange={(e) => setCopyPdfs(e.target.checked)} disabled={busy} />
          Also copy the PDFs into the library (uses disk space)
        </label>
        {libRoot && (
          <span className="muted xs ellipsis" title={libRoot}>
            in {libRoot}
          </span>
        )}
      </div>

      {/* 3 ─ go */}
      <div className="flow-go">
        {stage === 'idle' || stage === 'error' ? (
          <button className="btn primary big" type="submit" disabled={!ready}>
            {ready
              ? baseRun
                ? `Add ${files.length} PDF${files.length > 1 ? 's' : ''} and map “${label}” again`
                : `Map “${label}” in ${files.length} paper${files.length > 1 ? 's' : ''}`
              : 'Map proteins'}
          </button>
        ) : null}
        {!hasKey && (stage === 'idle' || stage === 'ready') && (
          <p className="muted xs">
            Mapping runs Savant live and needs your SubQ API key.{' '}
            <button type="button" className="linkish" onClick={onKey}>
              Add key
            </button>
          </p>
        )}
        {(stage === 'idle' || stage === 'error') && ready && (
          <p className="muted xs">
            {terms && terms.kind !== 'custom' && agent.strategy !== 'single'
              ? `The BodyProt agent plans one or more Savant reads of every paper for the ${terms.members.filter((m) => m.enabled).length} protein${terms.members.filter((m) => m.enabled).length === 1 ? '' : 's'}, then merges them; each localization comes with its quote, DOI and page.`
              : 'Savant reads every paper in one request and returns each localization with its quote, DOI and page.'}
          </p>
        )}

        {stage === 'uploading' && (
          <Progress label={`Uploading ${files.length} PDFs · ${fmtMB(sentBytes)} of ${fmtMB(totalBytes)}`} pct={uploadPct} time={elapsed} />
        )}
        {stage === 'parsing' && upload && (
          <Progress
            label={
              upload.phase === 'indexing'
                ? 'Building the corpus…'
                : `Extracting text with page markers · ${upload.done}/${upload.total || files.length} PDFs`
            }
            pct={parsePct}
            time={elapsed}
            sub={upload.current ?? undefined}
          />
        )}
        {stage === 'ready' && corpus && tooBig && (
          <div className="flow-note warn">
            <b>
              {corpus.papers.length} papers · {pagesOf(corpus).toLocaleString()} pages · {fmtTok(corpus.token_count)} tokens: more than Savant&apos;s 4M-token window.
            </b>
            <span className="muted xs">
              BodyProt maps them in several requests of about 3.8M tokens, keeping papers on the same topic together, then merges
              and reconciles the results.
            </span>
            <div className="actions">
              <button
                type="button"
                className="btn primary small"
                onClick={() => {
                  cancelled.current = false
                  jobId.current = null
                  extract(corpus).catch(failed)
                }}
              >
                Map all {corpus.papers.length} papers
              </button>
              <button type="button" className="btn ghost small" onClick={fit}>
                Only the first that fit one request
              </button>
            </div>
          </div>
        )}
        {stage === 'ready' && corpus && !tooBig && (
          <div className="flow-note">
            <span className="muted xs">
              {corpus.papers.length} papers ready ({pagesOf(corpus).toLocaleString()} pages, {fmtTok(corpus.token_count)} tokens).
            </span>
            <button type="button" className="btn primary small" onClick={() => {
                cancelled.current = false
                jobId.current = null
                extract(corpus).catch(failed)
              }}>
              Map now
            </button>
          </div>
        )}
        {stage === 'extracting' && offline && (
          <div className="flow-note warn" role="status">
            <b>Reconnecting to BodyProt… ({fmtClock((Date.now() - offline) / 1000)})</b>
            <span className="muted xs">The connection to the app dropped. Savant keeps reading on the server; progress comes back here as soon as it reconnects.</span>
          </div>
        )}
        {stage === 'extracting' && job?.agent && <AgentProgress job={job} elapsed={elapsed} />}
        {stage === 'extracting' && job && !job.agent && (
          <div className="run-panel">
            <div className="run-head">
              <span className="spinner" />
              <b>{phaseText[job.phase]}</b>
              <span className="run-clock mono">{fmtClock(elapsed)}</span>
            </div>
            {(job.batches ?? 1) > 1 && (
              <div className="batch-bar">
                <div className="batch-head xs">
                  <b>{job.phase === 'reconciling' ? 'All batches read' : `Batch ${job.batch ?? 1} of ${job.batches}`}</b>
                  <span className="muted">
                    {job.papers} papers · {(job.pages ?? 0).toLocaleString()} pages · {fmtTok(job.tokens)} tokens split into {job.batches} requests
                    {job.est_cost != null ? ` · est. up to $${job.est_cost.toFixed(2)}` : ''}
                  </span>
                </div>
                <div className="batch-cells">
                  {Array.from({ length: job.batches ?? 1 }, (_, i) => (
                    <i
                      key={i}
                      className={i < (job.batches_done ?? 0) ? 'done' : i === (job.batch ?? 1) - 1 && job.phase !== 'reconciling' ? 'now' : ''}
                    />
                  ))}
                  <i className={`rec ${job.phase === 'reconciling' ? 'now' : ''}`} title="Reconcile across batches" />
                </div>
                {job.findings_so_far ? <span className="muted xs">{job.findings_so_far} localizations so far</span> : null}
                {job.notes?.map((n, i) => (
                  <span key={i} className="warn-line xs">
                    {n}
                  </span>
                ))}
              </div>
            )}
            <div className="run-steps">
              {(['reading', 'reasoning', 'writing', 'verifying'] as const).map((p, i, all) => {
                const at = all.indexOf(job.phase as (typeof all)[number])
                return (
                  <span key={p} className={i < at ? 'done' : i === at ? 'now' : ''}>
                    {p === 'reading' ? 'Read' : p === 'reasoning' ? 'Reason' : p === 'writing' ? 'Write' : 'Verify'}
                  </span>
                )
              })}
            </div>
            <div className="muted xs mono">
              {(job.batches ?? 1) > 1
                ? `This batch: ${job.batch_papers ?? '…'} papers · ${(job.batch_pages ?? 0).toLocaleString()} pages · ${fmtTok(job.batch_tokens ?? 0)} tokens in`
                : `${job.papers} ${job.papers === 1 ? 'paper' : 'papers'}${job.pages ? ` · ${job.pages.toLocaleString()} pages` : ''} · ${fmtTok(job.tokens)} tokens in`}
              {job.reasoning_chars ? ` · ~${fmtTok(job.reasoning_chars / 4)} reasoning` : ''}
              {job.output_chars ? ` · ~${fmtTok(job.output_chars / 4)} written` : ''}
            </div>
            <div className="muted xs">
              Savant reasons deeply before writing; a run usually takes a few minutes and can pass 10 on large corpora. You
              can leave this page open.
            </div>
          </div>
        )}
        {busy && (
          <button type="button" className="btn ghost small cancel-btn" onClick={cancel}>
            ✕ Cancel
          </button>
        )}
        {error &&
          (error.text.startsWith('Cancelled') ? (
            <p className="muted xs">{error.text}</p>
          ) : (
            <div className="error-card" role="alert">
              <div className="error-head">
                <b>Mapping failed</b>
                <span className="muted xs">{new Date(error.at).toLocaleString()}</span>
                <button type="button" className="modal-x" aria-label="Dismiss" onClick={() => setError(null)}>
                  ×
                </button>
              </div>
              <p className="xs">{error.text}</p>
              {job?.notes?.length ? (
                <ul className="xs muted">
                  {job.notes.map((n, i) => (
                    <li key={i}>{n}</li>
                  ))}
                </ul>
              ) : null}
            </div>
          ))}
        {upload && upload.failed.length > 0 && stage !== 'uploading' && (
          <p className="muted xs">
            {upload.failed.length} PDF{upload.failed.length > 1 ? 's' : ''} could not be read and were skipped (
            {upload.failed
              .slice(0, 3)
              .map((x) => x.file)
              .join(', ')}
            {upload.failed.length > 3 ? '…' : ''}).
          </p>
        )}
      </div>
    </form>
  )
}

function Progress({ label, pct, time, sub }: { label: string; pct: number; time: number; sub?: string }) {
  return (
    <div className="run-panel">
      <div className="run-head">
        <b>{label}</b>
        <span className="run-clock mono">
          {pct}% · {fmtClock(time)}
        </span>
      </div>
      <div className="progress big">
        <i style={{ width: `${pct}%` }} />
      </div>
      {sub && <div className="muted xs ellipsis">{sub}</div>}
    </div>
  )
}
