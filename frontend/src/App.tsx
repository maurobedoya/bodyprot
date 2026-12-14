import { useEffect, useMemo, useState } from 'react'
import { ApiError, api, type CorpusState, type ExtractionResult, type Finding, type Health, type LibraryRun, type OpenedRun, type TokenUsage } from './api'
import { BodyAtlas, type Heatmap } from './components/BodyAtlas'
import { CellView } from './components/CellView'
import { DemoSetup } from './components/DemoSetup'
import { HistoryView } from './components/HistoryView'
import { KeySettings } from './components/KeySettings'
import { ThemeToggle } from './components/ThemeToggle'
import { Icon } from './components/Icons'
import { About } from './components/About'
import { MapFlow } from './components/MapFlow'
import { Markdown } from './components/Markdown'
import { UsageLine, UsageView } from './components/UsageView'
import { ProteinViewer } from './components/ProteinViewer'
import { ORGANS, mapOrgan, organLabel, speciesOf, type Species } from './lib/organs'

type View = 'atlas' | 'structure' | 'evidence' | 'ask' | 'history' | 'usage'

const NAV: Array<[View, string, string]> = [
  ['atlas', 'Atlas', 'atlas'],
  ['structure', 'Protein', 'protein'],
  ['evidence', 'Evidence', 'evidence'],
  ['ask', 'Ask', 'ask'],
  ['history', 'History', 'history'],
  ['usage', 'Usage', 'usage'],
]


function findingOrgan(f: Finding) {
  return mapOrgan(f.organ) || mapOrgan(f.tissue) || mapOrgan(f.cell_type)
}

function localHeatmap(findings: Finding[]): Heatmap {
  const out: Heatmap = {}
  for (const f of findings) {
    const id = findingOrgan(f)
    if (!id) continue
    if (!out[id]) out[id] = { count: 0, proteins: [] }
    out[id].count += 1
    if (!out[id].proteins.includes(f.protein.name)) out[id].proteins.push(f.protein.name)
  }
  return out
}

type ProteinRef = { name: string; gene: string; uniprot?: string }

export default function App() {
  const [view, setView] = useState<View>('atlas')
  const [corpus, setCorpus] = useState<CorpusState | null>(null)
  const [result, setResult] = useState<ExtractionResult | null>(null)
  const [proteinGroup, setProteinGroup] = useState('K2P channels')
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [health, setHealth] = useState<Health | null>(null)
  const [showKey, setShowKey] = useState(false)
  const [showAbout, setShowAbout] = useState(false)
  const [selectedOrgan, setSelectedOrgan] = useState<string | null>(null)
  const [selectedFinding, setSelectedFinding] = useState<number>(0)
  const [protein, setProtein] = useState<ProteinRef>({ name: 'TREK-1', gene: 'KCNK2', uniprot: 'O95069' })
  const [ask, setAsk] = useState('Where is TREK-1 expressed, and are there contradictions across papers?')
  const [answer, setAnswer] = useState('')
  const [answerUsage, setAnswerUsage] = useState<TokenUsage | null>(null)
  const [showUsage, setShowUsage] = useState(false)
  const [showDemo, setShowDemo] = useState(false)
  /** the saved run on screen (library), its earlier questions, and a run being extended with PDFs */
  const [libRun, setLibRun] = useState<LibraryRun | null>(null)
  const [pastAsks, setPastAsks] = useState<OpenedRun['asks']>([])
  const [baseRun, setBaseRun] = useState<LibraryRun | null>(null)
  const [showHistory, setShowHistory] = useState(false)

  const refreshHealth = () =>
    api
      .health()
      .then(setHealth)
      .catch(() => setHealth(null))
  useEffect(() => {
    refreshHealth()
  }, [])
  const subq = !!health?.subq_configured

  const proteins = useMemo(() => {
    const map = new Map<string, ProteinRef>()
    for (const f of result?.findings ?? []) {
      if (!map.has(f.protein.name))
        map.set(f.protein.name, {
          name: f.protein.name,
          gene: f.protein.gene || f.protein.uniprot || f.protein.name,
          uniprot: f.protein.uniprot || undefined,
        })
    }
    return Array.from(map.values())
  }, [result])

  useEffect(() => {
    if (proteins.length && !proteins.find((p) => p.name === protein.name)) setProtein(proteins[0])
  }, [proteins, protein.name])

  // the atlas shows human bodies or the mouse; each gets the findings of its species
  const [species, setSpecies] = useState<Species>('human')
  const speciesFindings = useMemo(
    () => (result?.findings ?? []).filter((f) => speciesOf(f.species)[species]),
    [result, species],
  )
  const mouseCount = useMemo(() => (result?.findings ?? []).filter((f) => speciesOf(f.species).mouse).length, [result])
  const heatmap = useMemo(() => localHeatmap(speciesFindings), [speciesFindings])
  const organFindings = useMemo(
    () => speciesFindings.filter((f) => findingOrgan(f) === selectedOrgan),
    [speciesFindings, selectedOrgan],
  )
  const proteinFindings = useMemo(
    () => (result?.findings ?? []).filter((f) => f.protein.name === protein.name),
    [result, protein.name],
  )

  async function guarded(label: string, fn: () => Promise<void>) {
    setBusy(true)
    setError(null)
    setStatus(label)
    try {
      await fn()
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) setView('atlas')
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
      setStatus(null)
    }
  }

  const loadDemo = (demo?: string) =>
    guarded('Loading open-access demo corpus…', async () => {
      const c = await api.loadDemo('default', demo)
      setCorpus(c)
      setLibRun(null)
      setPastAsks([])
      setStatus('Loading cached Savant localizations…')
      setResult(await api.extract(proteinGroup, c.corpus_id, { use_cache: true, force_live: false }))
      setView('atlas')
    })

  /** Open the demo's analyzed map from demo/results.json: no PDFs, no corpus, no key. */
  const viewDemoMap = (demo?: string) =>
    guarded('Opening the analyzed demo map…', async () => {
      setLibRun(null)
      setPastAsks([])
      setResult(await api.extract(proteinGroup, undefined, { demo_cached: true, demo }))
      setView('atlas')
    })

  const askCorpus = () => {
    if (!subq) return setShowKey(true)
    return guarded('Asking Savant over the corpus…', async () => {
      setAnswer('')
      setAnswerUsage(null)
      let id = corpus?.corpus_id
      if (!corpus) {
        const c = await api.loadDemo()
        setCorpus(c)
        id = c.corpus_id
      }
      const r = await api.chat(ask, id, libRun?.run_id)
      setAnswer(r.answer)
      setAnswerUsage(r.usage ?? null)
      if (libRun) setPastAsks((p) => [...p, { ts: Date.now() / 1000, question: ask, answer: r.answer, usage: r.usage ?? null }])
    })
  }

  /** Back to the start page: clears the results but keeps the loaded corpus and the API key. */
  function goHome() {
    setResult(null)
    setBaseRun(null)
    setView('atlas')
    setSelectedOrgan(null)
    setSelectedFinding(0)
    setAnswer('')
    setAnswerUsage(null)
    setError(null)
  }

  /** Show a saved run again: no Savant call. */
  function openSaved(o: OpenedRun) {
    setCorpus(o.corpus)
    setResult(o.result)
    setLibRun(o.meta)
    setPastAsks(o.asks)
    setProteinGroup(o.meta.protein_group)
    setBaseRun(null)
    setShowHistory(false)
    setSelectedOrgan(null)
    setSelectedFinding(0)
    setAnswer('')
    setAnswerUsage(null)
    setView('atlas')
  }

  /** Extend a saved run: back to the start page with the run preselected. */
  function addPdfsTo(run: LibraryRun) {
    goHome()
    setShowHistory(false)
    setBaseRun(run)
  }

  function openProtein(name: string) {
    const p = proteins.find((x) => x.name === name)
    if (p) setProtein(p)
    setView('structure')
  }

  /* ---------------------------------------------------------- landing */

  const keyModal = (
    <>
      {showAbout && <About onClose={() => setShowAbout(false)} />}
      {showKey && <KeySettings health={health} onClose={() => setShowKey(false)} onChanged={refreshHealth} />}
      {showUsage && (
        <div className="modal-backdrop" onClick={() => setShowUsage(false)}>
          <div className="glass modal wide" onClick={(e) => e.stopPropagation()}>
            <button className="modal-x" onClick={() => setShowUsage(false)} aria-label="Close">
              ×
            </button>
            <UsageView />
          </div>
        </div>
      )}
      {showHistory && (
        <div className="modal-backdrop" onClick={() => setShowHistory(false)}>
          <div className="glass modal wide xwide" onClick={(e) => e.stopPropagation()}>
            <button className="modal-x" onClick={() => setShowHistory(false)} aria-label="Close">
              ×
            </button>
            <HistoryView onOpen={openSaved} onAddPdfs={addPdfsTo} />
          </div>
        </div>
      )}
    </>
  )

  if (!result) {
    return (
      <div className="landing">
        <BodyAtlas heatmap={{}} selected={null} onSelect={() => {}} compact />
        <div className="landing-veil" />
        <header className="topbar floating">
          <div className="topbar-left">
            <Brand />
          </div>
          <div className="topbar-meta">
          <ThemeToggle />
          <button className="pill key-pill" onClick={() => setShowAbout(true)} title="About BodyProt and credits">
            About
          </button>
            <button className="pill key-pill" onClick={() => setShowHistory(true)} title="Saved searches">
              <Icon name="history" size={14} /> History
            </button>
            <button className="pill key-pill" onClick={() => setShowUsage(true)} title="Tokens spent and estimated cost">
              <Icon name="usage" size={14} /> Usage
            </button>
            <KeyPill health={health} onClick={() => setShowKey(true)} />
          </div>
        </header>
        <section className="hero">
          <div className="eyebrow">Long-context protein atlas</div>
          <h1>
            See where proteins live
            <span>across every paper at once.</span>
          </h1>
          <p>
            Give Savant a folder of papers. Every request reads all of them at once, and the BodyProt agent plans as many
            requests as your proteins need, then maps every localization onto organs, cells and 3D structures, each with its
            quote, DOI and page.
          </p>

          <MapFlow
            proteinGroup={proteinGroup}
            setProteinGroup={setProteinGroup}
            hasKey={subq}
            onKey={() => setShowKey(true)}
            baseRun={baseRun}
            onClearBase={() => setBaseRun(null)}
            onResult={(r, c, saved) => {
              setCorpus(c)
              setResult(r)
              setLibRun(saved)
              setPastAsks([])
              setBaseRun(null)
              setView('atlas')
            }}
          />

          <div className="demo-toggle">
            <button className={`btn ghost small ${showDemo ? 'on' : ''}`} onClick={() => setShowDemo((v) => !v)}>
              {showDemo ? '× Hide the demos' : '▶ No papers at hand? Try a demo'}
            </button>
            {!showDemo && (
              <span className="muted xs">
                Two analyzed sets of open-access papers: 244 on potassium channels and 214 on K2P channels. Each map opens
                instantly.
              </span>
            )}
          </div>
          {showDemo && <DemoSetup busy={busy} hasKey={subq} onOpen={loadDemo} onView={viewDemoMap} onKey={() => setShowKey(true)} />}
          {status && <p className="status">{status}</p>}
          {error && <p className="error">{error}</p>}
        </section>
        {keyModal}
      </div>
    )
  }

  /* ------------------------------------------------------------- app */

  const finding = result.findings[selectedFinding]
  const organProteins = heatmap[selectedOrgan ?? '']?.proteins ?? []
  const litOrgans = ORGANS.filter((o) => heatmap[o.id]?.count).sort((a, b) => heatmap[b.id].count - heatmap[a.id].count)
  const pageCount = corpus?.papers.reduce((n, p) => n + (p.page_count || 0), 0) ?? 0

  return (
    <div className="studio">
      <header className="topbar">
        <div className="topbar-left">
          <Brand onClick={goHome} />
          <button className="home-btn" onClick={goHome} disabled={busy} title="Start over: back to the start page">
            <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden>
              <path d="M4 11l8-7 8 7v9h-5.5v-6h-5v6H4z" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" />
            </svg>
            New search
          </button>
        </div>
        <div className="topbar-meta">
          <ThemeToggle />
          <button className="pill key-pill" onClick={() => setShowAbout(true)} title="About BodyProt and credits">
            About
          </button>
          <span className="pill mono">
            {corpus?.papers.length ?? result.paper_count} {(corpus?.papers.length ?? result.paper_count) === 1 ? 'paper' : 'papers'}
            {pageCount ? ` · ${pageCount.toLocaleString()} pages` : ''} · {(corpus?.token_count ?? result.token_count).toLocaleString()} tokens
          </span>
          <span className="pill mono">{result.findings.length} localizations</span>
          {libRun ? (
            <button className="pill warm" onClick={() => setView('history')} title={`Saved in ${libRun.folder}`}>
              <Icon name="folder" size={14} /> {libRun.folder}
              {result.cached ? ' · saved run' : ' · saved'}
            </button>
          ) : (
            result.cached && <span className="pill warm">Cached run</span>
          )}
          <KeyPill health={health} onClick={() => setShowKey(true)} />
        </div>
      </header>

      <nav className="rail">
        {NAV.map(([id, label, icon]) => (
          <button key={id} className={view === id ? 'on' : ''} onClick={() => setView(id)}>
            <span className="ico"><Icon name={icon} size={20} /></span>
            <span>{label}</span>
          </button>
        ))}
      </nav>

      <main className="stage">
        {(status || error) && (
          <div className="toast">
            {status && <span className="status">{status}</span>}
            {error && <span className="error">{error}</span>}
          </div>
        )}

        {view === 'atlas' && (
          <div className="stage-3d">
            <BodyAtlas
              heatmap={heatmap}
              selected={selectedOrgan}
              onSelect={setSelectedOrgan}
              species={species}
              onSpecies={(sp) => {
                setSpecies(sp)
                setSelectedOrgan(null)
              }}
            />
            {result.notes?.length ? (
              <details className="run-notes">
                <summary>
                  {result.notes.length} {result.notes.length === 1 ? 'issue' : 'issues'} during this run
                </summary>
                <ul>
                  {result.notes.map((n, i) => (
                    <li key={i}>{n}</li>
                  ))}
                </ul>
              </details>
            ) : null}
            <div className="species-note muted small">
              {species === 'mouse'
                ? `${speciesFindings.length} of ${result.findings.length} findings come from mouse work · “Lab Mouse” by Just8 (CC BY 4.0) · organs from micro-CT (Rosenhain et al. 2018, CC0) and Digimouse (CC BY-SA 4.0)`
                : `${speciesFindings.length} of ${result.findings.length} findings: human, unspecified or other species${mouseCount ? ` · ${mouseCount} from mouse, see Mouse` : ''}`}
            </div>

            <div className="organ-dock">
              {ORGANS.map((o) => (
                <button
                  key={o.id}
                  className={`${selectedOrgan === o.id ? 'on' : ''} ${heatmap[o.id]?.count ? 'lit' : ''}`}
                  onClick={() => setSelectedOrgan(selectedOrgan === o.id ? null : o.id)}
                >
                  {o.label}
                  {heatmap[o.id]?.count ? <b>{heatmap[o.id].count}</b> : null}
                </button>
              ))}
            </div>

            <aside className="glass side">
              {selectedOrgan ? (
                <>
                  <div className="eyebrow">Organ</div>
                  <h2>{organLabel(selectedOrgan)}</h2>
                  <p className="muted small">
                    {organFindings.length
                      ? `${organFindings.length} localization${organFindings.length > 1 ? 's' : ''} · ${organProteins.length} protein${organProteins.length > 1 ? 's' : ''}`
                      : 'No evidence in this corpus yet.'}
                  </p>
                  {organProteins.length > 0 && (
                    <div className="chips">
                      {organProteins.map((p) => (
                        <button key={p} className="chip" onClick={() => openProtein(p)} title="View 3D structure">
                          {p} <span className="arrow">⌬</span>
                        </button>
                      ))}
                    </div>
                  )}
                  <ul className="finding-list">
                    {organFindings.map((f, i) => (
                      <li key={`${f.protein.name}-${i}`}>
                        <div className="row">
                          <strong>{f.protein.name}</strong>
                          <span className="tag">{f.evidence_type.split(/[;,]/)[0]}</span>
                        </div>
                        <span className="muted">
                          {f.tissue || f.organ} · {f.cell_type}
                        </span>
                        <a className="mono doi" href={`https://doi.org/${f.source.doi}`} target="_blank" rel="noreferrer">
                          {f.source.doi} · p.{f.source.page}
                        </a>
                      </li>
                    ))}
                  </ul>
                  {organFindings.length > 0 && (
                    <>
                      <div className="eyebrow" style={{ marginTop: '1rem' }}>
                        Cell compartments
                      </div>
                      <CellView findings={organFindings} />
                    </>
                  )}
                </>
              ) : (
                <>
                  <div className="eyebrow">{result.protein_group}</div>
                  <h2>Evidence map</h2>
                  <p className="muted small">
                    Organs glow by the number of localizations found across the corpus. Select an organ to inspect the evidence, or
                    a protein to open its 3D structure.
                  </p>
                  <ul className="organ-summary">
                    {litOrgans.map((o) => (
                      <li key={o.id} onClick={() => setSelectedOrgan(o.id)}>
                        <span>{o.label}</span>
                        <span className="bar">
                          <i style={{ width: `${(heatmap[o.id].count / Math.max(...litOrgans.map((x) => heatmap[x.id].count))) * 100}%` }} />
                        </span>
                        <b className="mono">{heatmap[o.id].count}</b>
                      </li>
                    ))}
                  </ul>
                  <div className="eyebrow" style={{ marginTop: '1rem' }}>
                    Proteins
                  </div>
                  <div className="chips">
                    {proteins.map((p) => (
                      <button key={p.name} className="chip" onClick={() => openProtein(p.name)}>
                        {p.name} <span className="arrow">⌬</span>
                      </button>
                    ))}
                  </div>
                </>
              )}
            </aside>
          </div>
        )}

        {view === 'structure' && (
          <div className="stage-3d">
            <ProteinViewer key={protein.gene} gene={protein.gene} uniprot={protein.uniprot} label={protein.name} />
            <aside className="glass side narrow">
              <div className="eyebrow">Proteins in corpus</div>
              <div className="chips">
                {(proteins.length ? proteins : [protein]).map((p) => (
                  <button key={p.name} className={`chip ${p.name === protein.name ? 'on' : ''}`} onClick={() => setProtein(p)}>
                    {p.name}
                  </button>
                ))}
              </div>
              <div className="eyebrow" style={{ marginTop: '1rem' }}>
                Localizations
              </div>
              <ul className="finding-list">
                {proteinFindings.map((f, i) => (
                  <li key={i}>
                    <div className="row">
                      <strong>{organLabel(findingOrgan(f)) || f.organ}</strong>
                      <span className="tag">{f.tissue}</span>
                    </div>
                    <span className="quote">{f.quote}</span>
                    <a className="mono doi" href={`https://doi.org/${f.source.doi}`} target="_blank" rel="noreferrer">
                      {f.source.doi} · p.{f.source.page}
                    </a>
                  </li>
                ))}
                {!proteinFindings.length && <li className="muted">No localizations for this protein.</li>}
              </ul>
            </aside>
          </div>
        )}

        {view === 'evidence' && (
          <div className="page">
            <div className="page-head">
              <div className="eyebrow">{result.protein_group}</div>
              <h2>Evidence</h2>
            </div>
            <div className="glass table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Protein</th>
                    <th>Where</th>
                    <th>Evidence</th>
                    <th>Citation</th>
                  </tr>
                </thead>
                <tbody>
                  {result.findings.map((f, i) => (
                    <tr key={i} className={i === selectedFinding ? 'on' : ''} onClick={() => setSelectedFinding(i)}>
                      <td>
                        {f.protein.name}
                        <div className="muted mono xs">{f.protein.gene}</div>
                      </td>
                      <td>
                        {f.organ}
                        <div className="muted">
                          {f.tissue} · {f.cell_type}
                        </div>
                      </td>
                      <td>
                        {f.evidence_type}
                        <div className="muted">{f.expression_level}</div>
                      </td>
                      <td className="mono xs">
                        {f.source.doi} · p.{f.source.page}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {finding && <blockquote className="quote-box">{finding.quote}</blockquote>}
          </div>
        )}

        {view === 'ask' && (
          <div className="page narrow">
            <div className="page-head">
              <div className="eyebrow">Savant</div>
              <h2>Ask the corpus</h2>
              <p className="muted">Answers must cite DOI + page. Uses the loaded corpus (or the demo cache). Needs your SubQ API key.</p>
            </div>
            <textarea className="field" value={ask} onChange={(e) => setAsk(e.target.value)} />
            <div>
              <button className="btn primary" disabled={busy || !ask.trim()} onClick={askCorpus}>
                {busy ? 'Thinking…' : 'Ask Savant'}
              </button>
            </div>
            {answer && (
              <div className="glass answer">
                <Markdown text={answer} papers={corpus?.papers} />
                {answerUsage && <UsageLine u={answerUsage} />}
              </div>
            )}
            {libRun && pastAsks.length > (answer ? 1 : 0) && (
              <div className="past-asks">
                <div className="eyebrow">Earlier questions on this run</div>
                {pastAsks
                  .slice(0, answer ? -1 : undefined)
                  .reverse()
                  .map((q) => (
                    <details key={q.ts} className="glass">
                      <summary>
                        {q.question} <span className="muted xs">· {new Date(q.ts * 1000).toLocaleString()}</span>
                      </summary>
                      <Markdown text={q.answer} papers={corpus?.papers} />
                      {q.usage && <UsageLine u={q.usage} />}
                    </details>
                  ))}
              </div>
            )}
          </div>
        )}

        {view === 'usage' && <UsageView />}
        {view === 'history' && (
          <div className="page wide-page">
            <HistoryView onOpen={openSaved} onAddPdfs={addPdfsTo} currentRunId={libRun?.run_id} />
          </div>
        )}

      </main>
      {keyModal}
    </div>
  )
}

function KeyPill({ health, onClick }: { health: Health | null; onClick: () => void }) {
  const ready = !!health?.subq_configured
  const label = !health
    ? 'Backend offline'
    : ready
      ? `Savant ready · ${health.key_source === 'browser' ? 'your key' : 'server key'}`
      : 'Add SubQ API key'
  return (
    <button className={`pill key-pill ${ready ? 'ok' : 'warm'}`} onClick={onClick} title="SubQ API key settings">
      <span className="led" />
      {label}
    </button>
  )
}

function Brand({ onClick }: { onClick?: () => void }) {
  return (
    <button className="brand" onClick={onClick} disabled={!onClick} title={onClick ? 'Back to start' : undefined}>
      <img className="logo-dark" src="/logo-dark.png" width="26" height="26" alt="" />
      <img className="logo-light" src="/logo-light.png" width="26" height="26" alt="" />
      <strong>BodyProt</strong>
    </button>
  )
}

