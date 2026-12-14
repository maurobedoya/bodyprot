import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { api, type AgentStrategy, type Member, type Suggestion, type TermSet } from '../api'
import { Icon } from './Icons'

/**
 * The search box: autocomplete from HGNC gene groups and UniProt/HGNC protein names, then the exact
 * proteins and every name they go by (TermSet). Most people never open "Advanced options": the box
 * resolves what they typed by itself. Advanced options lists the proteins and names, editable.
 */

export type AgentSettings = { strategy: AgentStrategy; maxRequests: number; concurrency: number; review: boolean }
export const DEFAULT_AGENT: AgentSettings = { strategy: 'auto', maxRequests: 12, concurrency: 3, review: true }

const EXAMPLES = ['K2P channels', 'TREK-1', 'Potassium channels', 'ACE2']

export function ProteinSearch({
  query,
  setQuery,
  terms,
  setTerms,
  agent,
  setAgent,
  disabled,
}: {
  query: string
  setQuery: (v: string) => void
  terms: TermSet | null
  setTerms: (t: TermSet | null) => void
  agent: AgentSettings
  setAgent: (a: AgentSettings) => void
  disabled?: boolean
}) {
  const [items, setItems] = useState<Suggestion[]>([])
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const [resolving, setResolving] = useState(false)
  const [lookupError, setLookupError] = useState<string | null>(null)
  const [advanced, setAdvanced] = useState(false)
  const typed = useRef(false) // the text changed by typing (not by a pick)
  const picked = useRef<string | null>(null) // text set by picking a suggestion (already being resolved)
  const resolveSeq = useRef(0)
  const box = useRef<HTMLDivElement>(null)

  // autocomplete
  useEffect(() => {
    if (!typed.current) return
    const q = query.trim()
    if (q.length < 2) {
      setItems([])
      return
    }
    const ctl = new AbortController()
    const t = setTimeout(() => {
      api
        .suggest(q, ctl.signal)
        .then((xs) => {
          setItems(xs)
          setActive(-1)
          setLookupError(null)
        })
        .catch((e) => {
          if (e?.name !== 'AbortError') setLookupError(String(e?.message || e))
        })
    }, 160)
    return () => {
      clearTimeout(t)
      ctl.abort()
    }
  }, [query])

  // resolve what was typed once typing pauses, so the summary appears without picking anything
  useEffect(() => {
    if (!typed.current) return
    const q = query.trim()
    if (q.length < 2) {
      setTerms(null)
      return
    }
    const t = setTimeout(() => resolve(q), 750)
    return () => clearTimeout(t)
  }, [query])

  // the text came from outside (an example chip, a saved run): resolve it once
  useEffect(() => {
    if (picked.current === query) return
    if (!typed.current && query.trim().length >= 2 && (!terms || terms.query !== query)) resolve(query.trim())
  }, [query])

  useEffect(() => {
    const close = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [])

  async function resolve(q: string, pick?: Suggestion) {
    const seq = ++resolveSeq.current
    setResolving(true)
    try {
      const t = await api.resolveTerms(q, pick?.id)
      if (seq !== resolveSeq.current) return
      if (pick) {
        // name the map after what was picked: the protein's everyday name, or the group's name
        t.label = pick.kind === 'protein' ? t.members[0]?.display || pick.label : pick.label
        t.query = t.label
      }
      setTerms(t)
      setLookupError(null)
    } catch (e) {
      if (seq !== resolveSeq.current) return
      setTerms(null)
      setLookupError(e instanceof Error ? e.message : String(e))
    } finally {
      if (seq === resolveSeq.current) setResolving(false)
    }
  }

  function choose(s: Suggestion) {
    typed.current = false
    setOpen(false)
    setItems([])
    picked.current = s.label
    setQuery(s.label)
    resolve(s.label, s)
  }

  function onKey(e: KeyboardEvent<HTMLInputElement>) {
    if (!open || !items.length) {
      if (e.key === 'ArrowDown' && items.length) setOpen(true)
      return
    }
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setActive((a) => Math.min(items.length - 1, a + 1))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActive((a) => Math.max(-1, a - 1))
    } else if (e.key === 'Enter') {
      e.preventDefault()
      if (active >= 0) choose(items[active])
      else {
        setOpen(false)
        resolve(query.trim())
      }
    } else if (e.key === 'Escape') setOpen(false)
  }

  const families = items.filter((x) => x.kind === 'family')
  const proteins = items.filter((x) => x.kind === 'protein')
  const enabled = terms?.members.filter((m) => m.enabled) ?? []
  const names = enabled.reduce((n, m) => n + m.synonyms.length, 0)
  const groups = new Set(terms?.members.map((m) => m.group).filter(Boolean))

  return (
    <div className="psearch" ref={box}>
      <div className="search-row">
        <Icon name="search" size={20} />
        <input
          id="protein-search"
          value={query}
          onChange={(e) => {
            typed.current = true
            picked.current = null
            setQuery(e.target.value)
            setOpen(true)
          }}
          onFocus={() => items.length && setOpen(true)}
          onKeyDown={onKey}
          placeholder="A protein, gene or family: TREK-1, KCNK2, K2P channels, kinases…"
          autoComplete="off"
          spellCheck={false}
          role="combobox"
          aria-expanded={open && items.length > 0}
          aria-controls="psearch-list"
          disabled={disabled}
        />
        {resolving && <span className="spinner" aria-label="Looking up" />}
      </div>

      {open && items.length > 0 && !disabled && (
        <div className="psearch-list" id="psearch-list" role="listbox">
          {families.length > 0 && <div className="psearch-head">Protein families · HGNC gene groups</div>}
          {families.map((s) => (
            <Option key={s.id} s={s} on={items.indexOf(s) === active} onPick={choose} />
          ))}
          {proteins.length > 0 && <div className="psearch-head">Proteins · HGNC / UniProt</div>}
          {proteins.map((s) => (
            <Option key={s.id} s={s} on={items.indexOf(s) === active} onPick={choose} />
          ))}
        </div>
      )}

      <div className="chips">
        {EXAMPLES.map((x) => (
          <button
            type="button"
            key={x}
            className={`chip ${query === x ? 'on' : ''}`}
            onClick={() => {
              typed.current = false
              picked.current = null
              setQuery(x)
            }}
            disabled={disabled}
          >
            {x}
          </button>
        ))}
      </div>

      {lookupError && <p className="muted xs">Name lookup unavailable ({lookupError}). Savant will search the text as typed.</p>}

      {terms && (
        <div className="terms-summary">
          <span className={`terms-kind ${terms.kind}`}>{terms.kind === 'family' ? 'Family' : terms.kind === 'protein' ? 'Protein' : 'Free text'}</span>
          <span className="terms-text">
            {terms.kind === 'custom' ? (
              <>No database match. Savant will look for “{terms.label}” as typed.</>
            ) : terms.kind === 'protein' ? (
              <>
                <b>{terms.members[0]?.display}</b>
                {terms.members[0] && terms.members[0].display !== terms.members[0].symbol && <span className="mono"> {terms.members[0].symbol}</span>}
                <span className="muted"> · {terms.members[0]?.name} · {names} names searched</span>
              </>
            ) : (
              <>
                <b>{enabled.length}</b>
                {enabled.length !== terms.members.length && <span className="muted">/{terms.members.length}</span>} proteins
                {groups.size > 1 && <span className="muted"> in {groups.size} subfamilies</span>}
                <span className="muted"> · {names} names · {terms.source.replace(/^HGNC gene group /, 'HGNC: ')}</span>
              </>
            )}
          </span>
          <button type="button" className={`adv-toggle ${advanced ? 'on' : ''}`} onClick={() => setAdvanced((a) => !a)} aria-expanded={advanced}>
            <Icon name="sliders" size={15} /> Advanced options
            <span className="chev">
              <Icon name="chevron" size={14} />
            </span>
          </button>
        </div>
      )}

      {terms && advanced && (
        <AdvancedTerms terms={terms} setTerms={setTerms} agent={agent} setAgent={setAgent} disabled={disabled} />
      )}
    </div>
  )
}

function Option({ s, on, onPick }: { s: Suggestion; on: boolean; onPick: (s: Suggestion) => void }) {
  return (
    <button
      type="button"
      role="option"
      aria-selected={on}
      className={`psearch-opt ${on ? 'on' : ''}`}
      onMouseDown={(e) => {
        e.preventDefault()
        onPick(s)
      }}
    >
      <Icon name={s.kind === 'family' ? 'family' : 'protein'} size={16} />
      <span className="opt-label">{s.kind === 'protein' ? <span className="mono">{s.label}</span> : s.label}</span>
      <span className="opt-detail muted">{s.detail}</span>
    </button>
  )
}

/* ------------------------------------------------------------------ advanced options */

const PAGE = 40

function AdvancedTerms({
  terms,
  setTerms,
  agent,
  setAgent,
  disabled,
}: {
  terms: TermSet
  setTerms: (t: TermSet) => void
  agent: AgentSettings
  setAgent: (a: AgentSettings) => void
  disabled?: boolean
}) {
  const [filter, setFilter] = useState('')
  const [shown, setShown] = useState(PAGE)
  const [adding, setAdding] = useState('')
  const [addHits, setAddHits] = useState<Suggestion[]>([])
  const [addErr, setAddErr] = useState<string | null>(null)

  const update = (members: Member[]) => setTerms({ ...terms, members })
  const patch = (symbol: string, p: Partial<Member>) => update(terms.members.map((m) => (m.symbol === symbol ? { ...m, ...p } : m)))

  const visible = useMemo(() => {
    const f = filter.trim().toLowerCase()
    if (!f) return terms.members
    return terms.members.filter(
      (m) => m.symbol.toLowerCase().includes(f) || m.name.toLowerCase().includes(f) || m.group.toLowerCase().includes(f) || m.synonyms.some((s) => s.toLowerCase().includes(f)),
    )
  }, [terms.members, filter])

  const byGroup = useMemo(() => {
    const out = new Map<string, Member[]>()
    for (const m of visible.slice(0, shown)) {
      const g = m.group || terms.label
      if (!out.has(g)) out.set(g, [])
      out.get(g)!.push(m)
    }
    return out
  }, [visible, shown, terms.label])

  useEffect(() => {
    const q = adding.trim()
    if (q.length < 2) {
      setAddHits([])
      return
    }
    const ctl = new AbortController()
    const t = setTimeout(() => {
      api
        .suggest(q, ctl.signal)
        .then((xs) => setAddHits(xs.filter((x) => x.kind === 'protein').slice(0, 5)))
        .catch(() => {})
    }, 160)
    return () => {
      clearTimeout(t)
      ctl.abort()
    }
  }, [adding])

  async function addMember(symbol: string) {
    setAddErr(null)
    if (terms.members.some((m) => m.symbol === symbol)) {
      patch(symbol, { enabled: true })
      setAdding('')
      return
    }
    try {
      const m = await api.member(symbol)
      update([...terms.members, { ...m, group: 'Added by you' }])
      setAdding('')
      setAddHits([])
    } catch (e) {
      setAddErr(e instanceof Error ? e.message : String(e))
    }
  }

  const on = terms.members.filter((m) => m.enabled).length
  const multi = byGroup.size > 1

  return (
    <div className="adv glass-soft">
      <div className="adv-sec">
        <div className="adv-title">How Savant reads the papers</div>
        <div className="seg adv-seg" role="radiogroup">
          {(
            [
              ['auto', 'Agent plans the reads', 'Recommended. Counts how often each protein is named, then groups them so every full read stays under what one answer can hold.'],
              ['per_protein', 'One read per protein', 'Most complete for a few proteins; more requests.'],
              ['single', 'One read for all', 'Fastest and cheapest; a big family gets cut at ~80 localizations.'],
            ] as const
          ).map(([k, label, hint]) => (
            <button
              type="button"
              key={k}
              role="radio"
              aria-checked={agent.strategy === k}
              className={agent.strategy === k ? 'on' : ''}
              onClick={() => setAgent({ ...agent, strategy: k })}
              title={hint}
              disabled={disabled}
            >
              {label}
            </button>
          ))}
        </div>
        <p className="muted xs adv-hint">
          {agent.strategy === 'auto'
            ? 'Each read covers the whole corpus. The agent scouts the papers, asks Savant for a plan, runs the reads, then merges and removes duplicates.'
            : agent.strategy === 'per_protein'
              ? 'One full-corpus read for every protein named in the papers (very frequent ones are split by organ system).'
              : 'A single full-corpus read for every protein, as before.'}
        </p>
        {agent.strategy !== 'single' && (
          <div className="adv-nums">
            <label>
              <span className="muted xs">At most</span>
              <input
                type="number"
                min={1}
                max={40}
                value={agent.maxRequests}
                onChange={(e) => setAgent({ ...agent, maxRequests: Math.max(1, Math.min(40, Number(e.target.value) || 1)) })}
                disabled={disabled}
              />
              <span className="muted xs">full reads</span>
            </label>
            <label>
              <input
                type="number"
                min={1}
                max={6}
                value={agent.concurrency}
                onChange={(e) => setAgent({ ...agent, concurrency: Math.max(1, Math.min(6, Number(e.target.value) || 1)) })}
                disabled={disabled}
              />
              <span className="muted xs">at a time</span>
            </label>
            <span className="muted xs">A read of ~3.8M tokens costs about $0.40 at list price.</span>
          </div>
        )}
        <label className="adv-switch">
          <input type="checkbox" checked={agent.review} onChange={(e) => setAgent({ ...agent, review: e.target.checked })} disabled={disabled} />
          <span>
            <b>Review the answers</b>
            <span className="muted xs">
              {' '}
              After the planned reads, re-ask any read whose answer was cut or failed, and proteins named in several papers that
              came back empty, in small groups pointed at the papers that name them (up to 8 extra reads). Turn off to stop after the
              planned reads.
            </span>
          </span>
        </label>
      </div>

      {terms.kind !== 'custom' && (
        <div className="adv-sec">
          <div className="adv-row-head">
            <div className="adv-title">
              Proteins and the names searched <span className="muted">· {on} of {terms.members.length} on</span>
            </div>
            <div className="adv-actions">
              <button type="button" className="linkish xs" onClick={() => update(terms.members.map((m) => ({ ...m, enabled: true })))} disabled={disabled}>
                all
              </button>
              <button type="button" className="linkish xs" onClick={() => update(terms.members.map((m) => ({ ...m, enabled: false })))} disabled={disabled}>
                none
              </button>
              {terms.members.length > 8 && (
                <input className="adv-filter" value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter…" />
              )}
            </div>
          </div>
          <p className="muted xs adv-hint">
            {terms.source}. Untick what you don’t want; remove a name that means something else in your papers, or add one they use.
            Proteins never named in the papers are skipped automatically.
          </p>

          <div className="adv-groups">
            {[...byGroup.entries()].map(([g, ms]) => {
              const all = terms.members.filter((m) => (m.group || terms.label) === g)
              const gOn = all.filter((m) => m.enabled).length
              return (
                <div key={g} className="adv-group">
                  {multi && (
                    <label className="adv-group-head">
                      <input
                        type="checkbox"
                        checked={gOn === all.length}
                        ref={(el) => {
                          if (el) el.indeterminate = gOn > 0 && gOn < all.length
                        }}
                        onChange={(e) => update(terms.members.map((m) => ((m.group || terms.label) === g ? { ...m, enabled: e.target.checked } : m)))}
                        disabled={disabled}
                      />
                      <span>{g}</span>
                      <span className="muted xs">
                        {gOn}/{all.length}
                      </span>
                    </label>
                  )}
                  {ms.map((m) => (
                    <MemberRow key={m.symbol} m={m} patch={(p) => patch(m.symbol, p)} disabled={disabled} />
                  ))}
                </div>
              )
            })}
          </div>
          {visible.length > shown && (
            <button type="button" className="linkish xs" onClick={() => setShown((n) => n + PAGE * 3)}>
              show {Math.min(PAGE * 3, visible.length - shown)} more of {visible.length - shown}
            </button>
          )}

          <div className="adv-add">
            <Icon name="plus" size={14} />
            <input value={adding} onChange={(e) => setAdding(e.target.value)} placeholder="Add a protein (name or gene)…" disabled={disabled} />
            {addHits.length > 0 && (
              <div className="adv-add-hits">
                {addHits.map((h) => (
                  <button type="button" key={h.id} onClick={() => addMember(h.label)}>
                    <span className="mono">{h.label}</span> <span className="muted xs">{h.detail}</span>
                  </button>
                ))}
              </div>
            )}
          </div>
          {addErr && <p className="warn-line xs">{addErr}</p>}
        </div>
      )}
    </div>
  )
}

function MemberRow({ m, patch, disabled }: { m: Member; patch: (p: Partial<Member>) => void; disabled?: boolean }) {
  const [more, setMore] = useState(false)
  const [draft, setDraft] = useState('')
  const extra = m.synonyms.filter((s) => s !== m.symbol)
  const short = extra.filter((s) => !s.includes(' '))
  const long = extra.filter((s) => s.includes(' '))
  const list = more ? [...short, ...long] : short.slice(0, 6)
  const hidden = short.length + long.length - list.length

  function add() {
    const v = draft.trim()
    if (v.length >= 2 && !m.synonyms.some((s) => s.toLowerCase() === v.toLowerCase())) patch({ synonyms: [...m.synonyms, v] })
    setDraft('')
  }

  return (
    <div className={`adv-member ${m.enabled ? '' : 'off'}`}>
      <input
        type="checkbox"
        className="adv-check"
        id={`m-${m.symbol}`}
        checked={m.enabled}
        onChange={(e) => patch({ enabled: e.target.checked })}
        disabled={disabled}
      />
      <label className="adv-member-id" htmlFor={`m-${m.symbol}`}>
        <b>{m.display || m.symbol}</b>
        {m.display !== m.symbol && <span className="mono xs">{m.symbol}</span>}
      </label>
      <div className="adv-names">
        {list.map((s) => (
          <span key={s} className="name-chip">
            {s}
            {!disabled && (
              <button type="button" aria-label={`Remove ${s}`} onClick={() => patch({ synonyms: m.synonyms.filter((x) => x !== s) })}>
                <Icon name="close" size={11} />
              </button>
            )}
          </span>
        ))}
        {hidden > 0 && (
          <button type="button" className="linkish xs" onClick={() => setMore(true)}>
            +{hidden} more
          </button>
        )}
        {more && (
          <button type="button" className="linkish xs" onClick={() => setMore(false)}>
            fewer
          </button>
        )}
        {!disabled && (
          <input
            className="name-add"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault()
                add()
              }
            }}
            onBlur={add}
            placeholder="+ name"
            aria-label={`Add a name for ${m.symbol}`}
          />
        )}
      </div>
      <div className="adv-member-name muted xs" title={m.uniprot ? `UniProt ${m.uniprot}` : undefined}>
        {m.name}
        {m.uniprot && <span className="mono"> · {m.uniprot}</span>}
      </div>
    </div>
  )
}
