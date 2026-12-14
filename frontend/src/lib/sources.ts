/**
 * Browser-side structure lookup. Everything is fetched straight from the
 * public APIs (all CORS-enabled): UniProt, RCSB PDB and AlphaFold DB.
 * The BodyProt backend proxy is only used as a last-resort fallback.
 */

export type StructureOption =
  | { kind: 'pdb'; id: string; title?: string; method?: string; resolution?: number | null }
  | { kind: 'alphafold'; id: string; url: string; cifUrl?: string; plddt?: number | null; title?: string }

export type ProteinInfo = {
  accession: string | null
  proteinName?: string
  gene?: string
  organism?: string
  length?: number
  options: StructureOption[]
}

const ACCESSION = /^([OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9]([A-Z][A-Z0-9]{2}[0-9]){1,2})$/

async function getJson<T>(url: string, init?: RequestInit, timeoutMs = 15000): Promise<T> {
  const ctrl = new AbortController()
  const t = setTimeout(() => ctrl.abort(), timeoutMs)
  try {
    const res = await fetch(url, { ...init, signal: ctrl.signal })
    if (!res.ok) throw new Error(`${res.status} ${res.statusText}`)
    return (await res.json()) as T
  } finally {
    clearTimeout(t)
  }
}

type UniprotEntry = {
  primaryAccession: string
  proteinDescription?: { recommendedName?: { fullName?: { value: string } } }
  genes?: Array<{ geneName?: { value: string } }>
  organism?: { scientificName?: string }
  sequence?: { length?: number }
}

export async function resolveUniprot(geneOrAcc: string, accessionHint?: string) {
  const hint = (accessionHint || '').trim().toUpperCase()
  const q = geneOrAcc.trim()
  const acc = ACCESSION.test(hint) ? hint : ACCESSION.test(q.toUpperCase()) ? q.toUpperCase() : null
  if (acc) {
    try {
      return await getJson<UniprotEntry>(`https://rest.uniprot.org/uniprotkb/${acc}.json`)
    } catch {
      return { primaryAccession: acc } as UniprotEntry
    }
  }
  const query = `(gene_exact:${q}) AND (organism_id:9606) AND (reviewed:true)`
  const url = `https://rest.uniprot.org/uniprotkb/search?format=json&size=1&query=${encodeURIComponent(query)}`
  const data = await getJson<{ results: UniprotEntry[] }>(url)
  return data.results?.[0] ?? null
}

/**
 * Experimental structures whose chain for this UniProt entry is the protein itself, not a short
 * peptide of it. Without the length filter, TASK-3 (KCNK9) resolves to 14-3-3 crystals that only
 * carry its last few C-terminal residues (3P1N, 3SMK, 6GHP...), which look nothing like a K2P channel.
 */
export async function searchPdb(accession: string, uniprotLength?: number): Promise<StructureOption[]> {
  const minLength = Math.max(30, Math.min(100, Math.round((uniprotLength || 200) * 0.4)))
  const body = {
    query: {
      type: 'group',
      logical_operator: 'and',
      nodes: [
        {
          type: 'terminal',
          service: 'text',
          parameters: {
            attribute: 'rcsb_polymer_entity_container_identifiers.reference_sequence_identifiers.database_accession',
            operator: 'exact_match',
            value: accession,
          },
        },
        {
          type: 'terminal',
          service: 'text',
          parameters: { attribute: 'entity_poly.rcsb_sample_sequence_length', operator: 'greater_or_equal', value: minLength },
        },
      ],
    },
    return_type: 'polymer_entity',
    request_options: {
      paginate: { start: 0, rows: 30 },
      sort: [{ sort_by: 'rcsb_entry_info.resolution_combined', direction: 'asc' }],
    },
  }
  try {
    const res = await fetch('https://search.rcsb.org/rcsbsearch/v2/query', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
    if (res.status === 204 || !res.ok) return []
    const data = (await res.json()) as { result_set?: Array<{ identifier: string }> }
    const ids = [...new Set((data.result_set ?? []).map((r) => r.identifier.split('_')[0]))].slice(0, 12)
    return ids.map((id) => ({ kind: 'pdb', id }) as StructureOption)
  } catch {
    return []
  }
}

export async function pdbEntryInfo(id: string) {
  try {
    const d = await getJson<{
      struct?: { title?: string }
      exptl?: Array<{ method?: string }>
      rcsb_entry_info?: { resolution_combined?: number[] }
    }>(`https://data.rcsb.org/rest/v1/core/entry/${id}`)
    return {
      title: d.struct?.title,
      method: d.exptl?.[0]?.method,
      resolution: d.rcsb_entry_info?.resolution_combined?.[0] ?? null,
    }
  } catch {
    return {}
  }
}

export async function alphafoldModel(accession: string): Promise<StructureOption | null> {
  try {
    const list = await getJson<
      Array<{ pdbUrl?: string; cifUrl?: string; globalMetricValue?: number; uniprotDescription?: string; entryId?: string }>
    >(`https://alphafold.ebi.ac.uk/api/prediction/${accession}`)
    const m = list?.[0]
    if (!m || !(m.pdbUrl || m.cifUrl)) return null
    return {
      kind: 'alphafold',
      id: m.entryId || `AF-${accession}-F1`,
      url: (m.pdbUrl || m.cifUrl)!,
      cifUrl: m.cifUrl,
      plddt: m.globalMetricValue ?? null,
      title: m.uniprotDescription,
    }
  } catch {
    return null
  }
}

export async function resolveProtein(gene: string, accessionHint?: string): Promise<ProteinInfo> {
  const entry = await resolveUniprot(gene, accessionHint).catch(() => null)
  const accession = entry?.primaryAccession ?? null
  const info: ProteinInfo = {
    accession,
    proteinName: entry?.proteinDescription?.recommendedName?.fullName?.value,
    gene: entry?.genes?.[0]?.geneName?.value ?? gene,
    organism: entry?.organism?.scientificName,
    length: entry?.sequence?.length,
    options: [],
  }
  if (!accession) return info
  const [pdbs, af] = await Promise.all([searchPdb(accession, info.length), alphafoldModel(accession)])
  info.options = [...(af ? [af] : []), ...pdbs]
  return info
}

export async function fetchStructureText(opt: StructureOption): Promise<string> {
  const urls =
    opt.kind === 'pdb'
      ? [`https://files.rcsb.org/download/${opt.id}.cif`, `https://files.rcsb.org/download/${opt.id}.pdb`]
      : [opt.url, ...(opt.cifUrl ? [opt.cifUrl] : [])]
  let lastErr: unknown = null
  for (const url of urls) {
    try {
      const res = await fetch(url)
      if (res.ok) return await res.text()
      lastErr = new Error(`${res.status} ${url}`)
    } catch (e) {
      lastErr = e
    }
  }
  throw lastErr instanceof Error ? lastErr : new Error('Structure download failed')
}

/** Last-resort: the BodyProt backend resolves + proxies the preferred structure. */
export async function fetchViaBackend(gene: string): Promise<string> {
  const res = await fetch(`/api/structures/${encodeURIComponent(gene)}/pdb`)
  if (!res.ok) throw new Error(await res.text())
  return res.text()
}
