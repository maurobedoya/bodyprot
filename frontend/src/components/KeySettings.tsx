import { useState } from 'react'
import { api, apiKey, type Health } from '../api'

type Props = {
  health: Health | null
  onClose: () => void
  onChanged: () => void
}

/** Modal: enter / verify / remove the user's own SubQ API key, with a short how-to. */
export function KeySettings({ health, onClose, onChanged }: Props) {
  const [key, setKey] = useState(apiKey.get())
  const [remember, setRemember] = useState(apiKey.remembered() || !apiKey.get())
  const [show, setShow] = useState(false)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)

  const saved = apiKey.get()

  async function verifyAndSave() {
    const k = key.trim()
    if (!k) return
    setBusy(true)
    setMsg(null)
    try {
      const r = await api.verifyKey(k)
      if (r.ok) {
        apiKey.set(k, remember)
        onChanged()
      }
      setMsg({ ok: r.ok, text: r.message })
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) })
    } finally {
      setBusy(false)
    }
  }

  function remove() {
    apiKey.clear()
    setKey('')
    setMsg({ ok: true, text: 'Key removed from this browser.' })
    onChanged()
  }

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal glass" role="dialog" aria-label="SubQ API key" onClick={(e) => e.stopPropagation()}>
        <button className="modal-x" onClick={onClose} aria-label="Close">
          ×
        </button>
        <div className="eyebrow">Settings</div>
        <h2>Your SubQ API key</h2>
        <p className="muted small">
          The cached demo atlas works without a key. You need one for <b>live Savant extraction</b>, <b>Ask</b>, and live
          comparisons on your own papers.
        </p>

        <div className="key-row">
          <input
            className="field mono"
            type={show ? 'text' : 'password'}
            value={key}
            placeholder="Paste your SubQ API key"
            autoComplete="off"
            autoFocus
            spellCheck={false}
            onChange={(e) => setKey(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && verifyAndSave()}
          />
          <button className="btn small ghost" onClick={() => setShow((s) => !s)}>
            {show ? 'Hide' : 'Show'}
          </button>
        </div>
        <label className="check small">
          <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
          Remember on this device (otherwise it is forgotten when you close the tab)
        </label>
        <div className="actions">
          <button className="btn primary" disabled={busy || !key.trim()} onClick={verifyAndSave}>
            {busy ? 'Verifying…' : 'Verify & save'}
          </button>
          {saved && (
            <button className="btn ghost" disabled={busy} onClick={remove}>
              Remove key
            </button>
          )}
        </div>
        {msg && <p className={msg.ok ? 'ok-text small' : 'error'}>{msg.text}</p>}
        {!saved && health?.server_key && (
          <p className="muted xs">A server key from .env (SUBQ_API_KEY) is in use. A key saved here takes priority.</p>
        )}

        <div className="guide">
          <div className="eyebrow">How to get a key</div>
          <ol>
            <li>
              Sign up or sign in at{' '}
              <a href="https://console.subq.ai" target="_blank" rel="noreferrer">
                console.subq.ai
              </a>
              .
            </li>
            <li>
              Open the{' '}
              <a href="https://console.subq.ai/api-keys" target="_blank" rel="noreferrer">
                API keys
              </a>{' '}
              page and create a new key. Copy it right away and keep it private, like a password.
            </li>
            <li>
              Add credit. Savant is pay-as-you-go (per token, no subscription): check your balance on the console Overview and
              top up under{' '}
              <a href="https://console.subq.ai/billing" target="_blank" rel="noreferrer">
                Billing
              </a>
              . One live run on the demo sends about 3.8M input tokens.
            </li>
            <li>Paste the key above and click Verify &amp; save.</li>
          </ol>
          <p className="muted xs">
            Your key stays in this browser and is sent only to your BodyProt backend (header <span className="mono">X-SubQ-Key</span>),
            which forwards it to api.subq.ai. It is never written to disk. Running your own server? You can instead set{' '}
            <span className="mono">SUBQ_API_KEY</span> in <span className="mono">.env</span>. Docs:{' '}
            <a href="https://docs.subq.ai" target="_blank" rel="noreferrer">
              docs.subq.ai
            </a>
            .
          </p>
        </div>
      </div>
    </div>
  )
}
