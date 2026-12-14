import { Fragment, type ReactNode } from 'react'

/**
 * Small Markdown renderer for Savant answers (no dependency): headings, paragraphs, bullet and
 * numbered lists, blockquotes, code, **bold**, *italic*, `code`, [links](url), and BodyProt's
 * citation markers [[DOI:10.x/y | p.N]], which become numbered chips linking to the paper.
 */

export type PaperRef = { doi: string; title?: string; year?: number | null }

type Cite = { doi: string; page: string }
type Source = { n: number; doi: string; pages: string[]; title?: string; year?: number | null }

// one marker: [[DOI:10.1234/abc | p.9]]  (also tolerates "doi:", "p. 9", "pp.3-4", ",", ";")
const MARKER = /\[\[\s*(?:DOI|doi)\s*:\s*([^\]|,;\s]+)\s*(?:[|,;]\s*p{1,2}\.?\s*([\w–-]+))?\s*\]\]/g

/** Paper titles from PMC carry markup such as <sup>+</sup> or &lt;sub&gt;: show plain text. */
function plainTitle(t?: string) {
  if (!t) return t
  const el = document.createElement('textarea')
  let out = t
  for (let i = 0; i < 2; i++) {
    el.innerHTML = out // decode entities (twice: some titles are double-escaped)
    out = el.value
  }
  return out.replace(/<[^>]+>/g, '').replace(/\s+/g, ' ').trim()
}

const pageKey = (p: string) => parseInt(p, 10) || 0

function cleanDoi(doi: string) {
  return doi.replace(/[.)]+$/, '').trim()
}

export function Markdown({ text, papers = [] }: { text: string; papers?: PaperRef[] }) {
  const byDoi = new Map(papers.map((p) => [p.doi.toLowerCase(), p]))
  const sources: Source[] = []
  const index = new Map<string, Source>()

  function sourceFor(c: Cite) {
    const key = c.doi.toLowerCase()
    let s = index.get(key)
    if (!s) {
      const meta = byDoi.get(key)
      s = { n: sources.length + 1, doi: c.doi, pages: [], title: plainTitle(meta?.title), year: meta?.year }
      index.set(key, s)
      sources.push(s)
    }
    if (c.page && !s.pages.includes(c.page)) {
      s.pages.push(c.page)
      s.pages.sort((a, b) => pageKey(a) - pageKey(b))
    }
    return s
  }

  /* --------------------------------------------------------- inline */

  let k = 0
  function inline(src: string): ReactNode[] {
    const out: ReactNode[] = []
    // tokens: citation runs | `code` | **bold** | __bold__ | *it* | _it_ | [text](url) | bare URL
    const TOKEN =
      /(\[\[\s*(?:DOI|doi)\s*:[^\]]+\]\](?:\s*[,;]\s*\[\[\s*(?:DOI|doi)\s*:[^\]]+\]\])*)|`([^`]+)`|\*\*([^*]+?)\*\*|__([^_]+?)__|\*([^*\s][^*]*?)\*|(?<![\w])_([^_\s][^_]*?)_(?![\w])|\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)|(https?:\/\/[^\s)]+)/g
    let last = 0
    for (const m of src.matchAll(TOKEN)) {
      if (m.index! > last) out.push(src.slice(last, m.index))
      last = m.index! + m[0].length
      const key = `t${k++}`
      if (m[1]) {
        const cites: Cite[] = []
        for (const c of m[1].matchAll(MARKER)) cites.push({ doi: cleanDoi(c[1]), page: c[2] || '' })
        out.push(
          <span className="cite-group" key={key}>
            {cites.map((c, i) => {
              const s = sourceFor(c)
              return (
                <a
                  key={i}
                  className="cite"
                  href={`https://doi.org/${c.doi}`}
                  target="_blank"
                  rel="noreferrer"
                  title={`${s.title ? s.title + ' · ' : ''}doi:${c.doi}${c.page ? ' · page ' + c.page : ''}`}
                >
                  <b>{s.n}</b>
                  {c.page && <span>p.{c.page}</span>}
                </a>
              )
            })}
          </span>,
        )
      } else if (m[2]) out.push(<code key={key}>{m[2]}</code>)
      else if (m[3] || m[4]) out.push(<strong key={key}>{inline(m[3] || m[4])}</strong>)
      else if (m[5] || m[6]) out.push(<em key={key}>{inline(m[5] || m[6])}</em>)
      else if (m[7])
        out.push(
          <a key={key} href={m[8]} target="_blank" rel="noreferrer">
            {inline(m[7])}
          </a>,
        )
      else if (m[9])
        out.push(
          <a key={key} href={m[9]} target="_blank" rel="noreferrer">
            {m[9]}
          </a>,
        )
    }
    if (last < src.length) out.push(src.slice(last))
    return out
  }

  /* ---------------------------------------------------------- blocks */

  const lines = text
    .replace(/\r\n?/g, '\n')
    // "([[DOI:x | p.1]], [[DOI:y | p.2]])" -> chips without the brackets around them
    .replace(/\(\s*((?:\[\[\s*(?:DOI|doi)\s*:[^\]]+\]\][\s,;]*)+)\)/g, (_m, run: string) => run.trim().replace(/[,;]$/, ''))
    .split('\n')
  const blocks: ReactNode[] = []
  let i = 0
  while (i < lines.length) {
    const line = lines[i]
    if (!line.trim()) {
      i++
      continue
    }
    if (/^```/.test(line)) {
      const body: string[] = []
      i++
      while (i < lines.length && !/^```/.test(lines[i])) body.push(lines[i++])
      i++
      blocks.push(<pre key={`b${i}`}>{body.join('\n')}</pre>)
      continue
    }
    const h = line.match(/^(#{1,4})\s+(.*)$/)
    if (h) {
      const level = Math.min(h[1].length + 2, 6)
      const Tag = `h${level}` as 'h3'
      blocks.push(<Tag key={`b${i}`}>{inline(h[2])}</Tag>)
      i++
      continue
    }
    if (/^\s*([-*•+])\s+/.test(line) || /^\s*\d+[.)]\s+/.test(line)) {
      const ordered = /^\s*\d+[.)]\s+/.test(line)
      const items: string[][] = []
      while (i < lines.length && lines[i].trim()) {
        const l = lines[i]
        const bullet = ordered ? l.match(/^\s*\d+[.)]\s+(.*)$/) : l.match(/^\s*[-*•+]\s+(.*)$/)
        if (bullet && !/^\s{4,}/.test(l)) items.push([bullet[1]])
        else if (items.length) items[items.length - 1].push(l.trim())
        else break
        i++
      }
      const List = ordered ? 'ol' : 'ul'
      blocks.push(
        <List key={`b${i}`}>
          {items.map((it, j) => (
            <li key={j}>{inline(it.join(' '))}</li>
          ))}
        </List>,
      )
      continue
    }
    if (/^>\s?/.test(line)) {
      const body: string[] = []
      while (i < lines.length && /^>\s?/.test(lines[i])) body.push(lines[i++].replace(/^>\s?/, ''))
      blocks.push(<blockquote key={`b${i}`}>{inline(body.join(' '))}</blockquote>)
      continue
    }
    const para: string[] = []
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^(#{1,4}\s|```|>\s?|\s*[-*•+]\s+|\s*\d+[.)]\s+)/.test(lines[i])
    )
      para.push(lines[i++])
    blocks.push(<p key={`b${i}`}>{inline(para.join(' '))}</p>)
  }

  return (
    <div className="md">
      {blocks.map((b, j) => (
        <Fragment key={j}>{b}</Fragment>
      ))}
      {sources.length > 0 && (
        <div className="md-sources">
          <div className="eyebrow">Sources cited</div>
          <ol>
            {sources.map((s) => (
              <li key={s.n}>
                <span className="cite static">
                  <b>{s.n}</b>
                </span>
                <div>
                  {s.title && <div className="src-title">{s.title}</div>}
                  <a className="mono doi" href={`https://doi.org/${s.doi}`} target="_blank" rel="noreferrer">
                    doi:{s.doi}
                  </a>
                  {s.pages.length > 0 && <span className="muted xs"> · p.{s.pages.join(', ')}</span>}
                  {s.year ? <span className="muted xs"> · {s.year}</span> : null}
                </div>
              </li>
            ))}
          </ol>
        </div>
      )}
    </div>
  )
}

