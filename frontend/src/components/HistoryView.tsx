import { useCallback, useEffect, useState } from 'react'
import { api, type LibraryOverview, type LibraryRun, type OpenedRun } from '../api'
import { fmtClock } from './MapFlow'
import { fmtInt, fmtUsd } from './UsageView'
import { Icon } from './Icons'

const fmtTok = (n: number) => (n >= 1_000_000 ? `${(n / 1_000_000).toFixed(2)}M` : n >= 1000 ? `${Math.round(n / 1000)}k` : `${n}`)
const fmtDate = (ts: number) =>
  new Date(ts * 1000).toLocaleString(undefined, { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })

/**
 * History of saved runs. Every mapping is saved as a folder inside the output folder; from here a
 * run reopens instantly (no Savant call), can get more PDFs, be moved to another folder or removed.
 */
export function HistoryView({
  onOpen,
  onAddPdfs,
  currentRunId,
}: {
  onOpen: (run: OpenedRun) => void
  onAddPdfs: (run: LibraryRun) => void
  currentRunId?: string | null
}) {
  const [data, setData] = useState<LibraryOverview | null>(null)
  const [folder, setFolder] = useState<string | null>(null)
  const [rootDraft, setRootDraft] = useState('')
  const [editRoot, setEditRoot] = useState(false)
  const [newFolder, setNewFolder] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const d = await api.library()
      setData(d)
      setRootDraft(d.config.root)
      setError(d.error)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }, [])
  useEffect(() => {
    void load()
  }, [load])

  async function act(label: string, fn: () => Promise<unknown>) {
    setBusy(label)
    setError(null)
    try {
      await fn()
      await load()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(null)
    }
  }

  const runs = (data?.runs ?? []).filter((r) => !folder || r.folder === folder)
  const total = runs.reduce((a, r) => a + r.total_cost_usd, 0)
  const byId = new Map((data?.runs ?? []).map((r) => [r.run_id, r]))

  return (
    <div className="history glass">
      <div className="history-head">
        <div>
          <div className="eyebrow">History</div>
          <h2>Saved searches</h2>
          <p className="muted xs">
            Every mapping is saved with its PDFs, the text Savant read, the result and its cost. Opening one shows it again
            without asking Savant; you can still ask new questions or add more PDFs.
          </p>
        </div>
        <div className="history-root">
          <span className="muted xs">Output folder</span>
          {editRoot ? (
            <form
              className="root-form"
              onSubmit={(e) => {
                e.preventDefault()
                void act('root', async () => {
                  await api.setLibraryRoot(rootDraft)
                  setEditRoot(false)
                  setFolder(null)
                })
              }}
            >
              <input value={rootDraft} onChange={(e) => setRootDraft(e.target.value)} placeholder="D:\bodyprot_runs" autoFocus />
              <button className="btn primary small" disabled={busy === 'root'}>
                Save
              </button>
              <button type="button" className="btn ghost small" onClick={() => setEditRoot(false)}>
                Cancel
              </button>
            </form>
          ) : (
            <div className="root-show">
              <code title={data?.config.resolved}>{data?.config.root ?? '…'}</code>
              <button className="linkish xs" onClick={() => setEditRoot(true)}>
                change
              </button>
            </div>
          )}
          {editRoot && <span className="muted xs">Any folder on this computer, e.g. D:\bodyprot_runs. New runs are saved there.</span>}
        </div>
      </div>

      <div className="history-body">
        <aside className="history-folders">
          <button className={!folder ? 'on' : ''} onClick={() => setFolder(null)}>
            All <b>{data?.runs.length ?? 0}</b>
          </button>
          {data?.folders.map((f) => (
            <button key={f.name} className={folder === f.name ? 'on' : ''} onClick={() => setFolder(f.name)}>
              <Icon name="folder" size={14} /> {f.name} <b>{f.runs}</b>
            </button>
          ))}
          <form
            className="new-folder"
            onSubmit={(e) => {
              e.preventDefault()
              if (!newFolder.trim()) return
              void act('folder', async () => {
                await api.createFolder(newFolder)
                setFolder(newFolder.trim())
                setNewFolder('')
              })
            }}
          >
            <input value={newFolder} onChange={(e) => setNewFolder(e.target.value)} placeholder="+ New folder" />
          </form>
        </aside>

        <div className="history-runs">
          {!runs.length && (
            <p className="muted">
              {data ? 'No saved runs here yet. Map your PDFs from the start page; each run is saved automatically.' : 'Loading…'}
            </p>
          )}
          {runs.length > 0 && (
            <table className="history-table">
              <thead>
                <tr>
                  <th>Search</th>
                  <th>Date</th>
                  <th className="num">Papers</th>
                  <th className="num">Tokens in</th>
                  <th className="num">Out (reasoning)</th>
                  <th className="num">Time</th>
                  <th className="num">Cost</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {runs.map((r) => (
                  <tr key={r.run_id} className={r.run_id === currentRunId ? 'current' : ''}>
                    <td>
                      <b>{r.protein_group}</b>
                      <div className="muted xs">
                        <Icon name="folder" size={13} /> {r.folder} · {r.findings} localizations
                        {r.parent && byId.get(r.parent) ? ` · adds PDFs to the ${fmtDate(byId.get(r.parent)!.created)} run` : ''}
                        {r.parent && !byId.get(r.parent) ? ' · extends an earlier run' : ''}
                      </div>
                    </td>
                    <td className="xs">{fmtDate(r.created)}</td>
                    <td className="num">{r.paper_count}</td>
                    <td className="num mono" title={`${fmtInt(r.usage.prompt_tokens)} prompt tokens`}>
                      {fmtTok(r.usage.prompt_tokens || r.token_count)}
                    </td>
                    <td className="num mono" title={`${fmtInt(r.usage.completion_tokens)} output tokens, ${fmtInt(r.usage.reasoning_tokens)} of them reasoning`}>
                      {fmtTok(r.usage.completion_tokens)} ({fmtTok(r.usage.reasoning_tokens)})
                    </td>
                    <td className="num mono">{fmtClock(r.seconds)}</td>
                    <td className="num mono" title={`Mapping ${fmtUsd(r.usage.cost_usd)} + ${r.asks.count} question(s) ${fmtUsd(r.asks.cost_usd)}`}>
                      {fmtUsd(r.total_cost_usd)}
                      {r.asks.count > 0 && <div className="muted xs">incl. {r.asks.count} ask{r.asks.count > 1 ? 's' : ''}</div>}
                    </td>
                    <td className="row-actions">
                      <button
                        className="btn primary small"
                        disabled={!!busy}
                        onClick={() =>
                          act(`open-${r.run_id}`, async () => {
                            onOpen(await api.openRun(r.run_id))
                          })
                        }
                      >
                        {busy === `open-${r.run_id}` ? 'Opening…' : 'Open'}
                      </button>
                      <button className="btn ghost small" disabled={!!busy} onClick={() => onAddPdfs(r)} title="Merge more PDFs and map again">
                        + PDFs
                      </button>
                      <select
                        value=""
                        disabled={!!busy}
                        title="Move to another folder"
                        onChange={(e) => {
                          const to = e.target.value === '__new__' ? window.prompt('New folder name')?.trim() : e.target.value
                          if (to) void act('move', () => api.moveRun(r.run_id, to))
                        }}
                      >
                        <option value="">Move…</option>
                        {data?.folders
                          .filter((f) => f.name !== r.folder)
                          .map((f) => (
                            <option key={f.name} value={f.name}>
                              {f.name}
                            </option>
                          ))}
                        <option value="__new__">New folder…</option>
                      </select>
                      <button
                        className="linkish xs danger"
                        disabled={!!busy}
                        onClick={() => {
                          if (window.confirm(`Remove “${r.protein_group}” (${fmtDate(r.created)}) from the history? It is moved to the .trash folder inside the output folder.`))
                            void act('delete', () => api.deleteRun(r.run_id))
                        }}
                      >
                        remove
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr>
                  <td colSpan={6} className="muted xs">
                    {runs.length} run{runs.length > 1 ? 's' : ''}
                    {folder ? ` in ${folder}` : ''} · estimated at list prices
                  </td>
                  <td className="num mono">
                    <b>{fmtUsd(total)}</b>
                  </td>
                  <td />
                </tr>
              </tfoot>
            </table>
          )}
          {error && <p className="error">{error}</p>}
        </div>
      </div>
    </div>
  )
}
