import { useEffect, useState } from 'react'
import { api, type TokenUsage, type UsageSummary } from '../api'

const KIND: Record<string, string> = {
  bodyprot_extraction: 'Extraction',
  ask: 'Ask',
  chat: 'Chat',
  'chat-stream': 'Chat',
}

export const fmtInt = (n: number) => n.toLocaleString()
export function fmtUsd(n: number) {
  if (!n) return '$0.00'
  if (n < 0.01) return `$${n.toFixed(4)}`
  return `$${n.toFixed(n < 1 ? 3 : 2)}`
}

/** One-line summary under an Ask answer. */
export function UsageLine({ u }: { u: TokenUsage }) {
  return (
    <p className="muted xs mono usage-line">
      {fmtInt(u.prompt_tokens)} in{u.cached_tokens ? ` (${fmtInt(u.cached_tokens)} cached)` : ''} · {fmtInt(u.completion_tokens)} out
      {u.reasoning_tokens ? ` (${fmtInt(u.reasoning_tokens)} reasoning)` : ''} · ≈ {fmtUsd(u.cost_usd)}
    </p>
  )
}

function Totals({ title, t }: { title: string; t: UsageSummary['session'] }) {
  return (
    <div className="glass usage-card">
      <div className="eyebrow">{title}</div>
      <div className="usage-big">{fmtUsd(t.cost_usd)}</div>
      <div className="muted xs">estimated · {t.requests} request{t.requests === 1 ? '' : 's'}</div>
      <dl>
        <dt>Input</dt>
        <dd className="mono">{fmtInt(t.prompt_tokens - t.cached_tokens)}</dd>
        <dt>Cached input</dt>
        <dd className="mono">{fmtInt(t.cached_tokens)}</dd>
        <dt>Output</dt>
        <dd className="mono">{fmtInt(t.completion_tokens)}</dd>
        <dt className="sub">of which reasoning</dt>
        <dd className="mono sub">{fmtInt(t.reasoning_tokens)}</dd>
        <dt>Total tokens</dt>
        <dd className="mono">{fmtInt(t.total_tokens)}</dd>
      </dl>
    </div>
  )
}

export function UsageView() {
  const [u, setU] = useState<UsageSummary | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const load = () =>
    api
      .usage()
      .then((x) => {
        setU(x)
        setErr(null)
      })
      .catch((e) => setErr(e instanceof Error ? e.message : String(e)))
  useEffect(() => {
    load()
  }, [])

  return (
    <div className="page narrow">
      <div className="page-head">
        <div className="eyebrow">Savant</div>
        <h2>Usage &amp; cost</h2>
        <p className="muted">
          Tokens reported by SubQ for every request this app sent. SubQ does not return a price, so cost is estimated from the
          list prices below. Your real balance and charges are in the{' '}
          <a className="link" href={u?.console_url || 'https://console.subq.ai'} target="_blank" rel="noreferrer">
            SubQ console
          </a>
          .
        </p>
      </div>
      {err && <p className="error">{err}</p>}
      {u && (
        <>
          <div className="usage-grid">
            <Totals title="This session" t={u.session} />
            <Totals title="All time (this machine)" t={u.all_time} />
          </div>

          <div className="glass usage-prices">
            <div className="eyebrow">Prices used · USD per 1M tokens</div>
            <div className="mono small">
              input ${u.prices.input_per_m.toFixed(2)} · cached input ${u.prices.cached_input_per_m.toFixed(2)} · output ${u.prices.output_per_m.toFixed(2)}
            </div>
            <div className="muted xs">
              {u.prices.note} Source:{' '}
              <a className="link" href={u.prices.source} target="_blank" rel="noreferrer">
                {u.prices.source.replace('https://', '')}
              </a>
              . Change them with PRICE_INPUT_PER_M, PRICE_CACHED_INPUT_PER_M and PRICE_OUTPUT_PER_M in .env.
            </div>
          </div>

          <div className="glass table-wrap">
            <table>
              <thead>
                <tr>
                  <th>When</th>
                  <th>Request</th>
                  <th>Input</th>
                  <th>Output</th>
                  <th>Time</th>
                  <th>Cost</th>
                </tr>
              </thead>
              <tbody>
                {u.requests.map((r, i) => (
                  <tr key={i} className="static">
                    <td className="xs">{new Date(r.ts * 1000).toLocaleString()}</td>
                    <td>
                      {KIND[r.kind] || r.kind}
                      <div className="muted xs">{r.key_source === 'browser' ? 'your key' : r.key_source === 'server' ? 'server key' : ''}</div>
                    </td>
                    <td className="mono xs">
                      {fmtInt(r.prompt_tokens)}
                      {r.cached_tokens ? <div className="muted">{fmtInt(r.cached_tokens)} cached</div> : null}
                    </td>
                    <td className="mono xs">
                      {fmtInt(r.completion_tokens)}
                      {r.reasoning_tokens ? <div className="muted">{fmtInt(r.reasoning_tokens)} reasoning</div> : null}
                    </td>
                    <td className="mono xs">{r.seconds != null ? `${r.seconds}s` : '—'}</td>
                    <td className="mono xs">{fmtUsd(r.cost_usd)}</td>
                  </tr>
                ))}
                {!u.requests.length && (
                  <tr className="static">
                    <td colSpan={6} className="muted">
                      No Savant requests yet. Cached demo runs cost nothing; Ask and live extraction are logged here.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          <div className="actions">
            <button className="btn small ghost" onClick={load}>
              Refresh
            </button>
            {u.requests.length > 0 && (
              <button
                className="btn small ghost"
                onClick={() => {
                  if (confirm('Clear the local usage log? Your SubQ console is not affected.')) api.clearUsage().then(setU)
                }}
              >
                Clear log
              </button>
            )}
          </div>
        </>
      )}
    </div>
  )
}
