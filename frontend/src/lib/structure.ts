/**
 * Minimal, dependency-free parsers for PDB and mmCIF coordinate files,
 * plus a light secondary-structure assignment when the file carries none
 * (e.g. some AlphaFold models).
 */

export type SS = 'helix' | 'sheet' | 'coil'

export type AtomRec = {
  name: string
  element: string
  resName: string
  chain: string
  resSeq: number
  iCode: string
  x: number
  y: number
  z: number
  b: number
  hetero: boolean
}

export type Residue = {
  chain: string
  resSeq: number
  resName: string
  ca: [number, number, number]
  o: [number, number, number] | null
  b: number
  ss: SS
}

export type Chain = { id: string; residues: Residue[] }

export type Ligand = { resName: string; atoms: AtomRec[] }

export type Structure = {
  chains: Chain[]
  ligands: Ligand[]
  atoms: AtomRec[]
  center: [number, number, number]
  radius: number
  residueCount: number
  hadSecondaryStructure: boolean
}

type Range = { chain: string; start: number; end: number; kind: SS }

const WATER = new Set(['HOH', 'WAT', 'DOD', 'H2O'])

function guessElement(name: string, given: string) {
  if (given) return given.trim().toUpperCase()
  const n = name.replace(/[^A-Za-z]/g, '')
  return (n[0] || 'C').toUpperCase()
}

/* ------------------------------------------------------------------ PDB */

export function parsePdb(text: string): { atoms: AtomRec[]; ranges: Range[] } {
  const atoms: AtomRec[] = []
  const ranges: Range[] = []
  let modelSeen = false
  for (const line of text.split(/\r?\n/)) {
    const rec = line.slice(0, 6)
    if (rec === 'MODEL ') {
      if (modelSeen) break
      modelSeen = true
      continue
    }
    if (rec === 'ENDMDL') break
    if (rec === 'HELIX ') {
      ranges.push({
        chain: line.slice(19, 20).trim(),
        start: parseInt(line.slice(21, 25)),
        end: parseInt(line.slice(33, 37)),
        kind: 'helix',
      })
      continue
    }
    if (rec === 'SHEET ') {
      ranges.push({
        chain: line.slice(21, 22).trim(),
        start: parseInt(line.slice(22, 26)),
        end: parseInt(line.slice(33, 37)),
        kind: 'sheet',
      })
      continue
    }
    if (rec !== 'ATOM  ' && rec !== 'HETATM') continue
    const altLoc = line[16]
    if (altLoc && altLoc !== ' ' && altLoc !== 'A' && altLoc !== '1') continue
    const name = line.slice(12, 16).trim()
    atoms.push({
      name,
      element: guessElement(name, line.slice(76, 78)),
      resName: line.slice(17, 20).trim(),
      chain: line.slice(21, 22).trim() || 'A',
      resSeq: parseInt(line.slice(22, 26)),
      iCode: line.slice(26, 27).trim(),
      x: parseFloat(line.slice(30, 38)),
      y: parseFloat(line.slice(38, 46)),
      z: parseFloat(line.slice(46, 54)),
      b: parseFloat(line.slice(60, 66)) || 0,
      hetero: rec === 'HETATM',
    })
  }
  return { atoms: atoms.filter((a) => Number.isFinite(a.x)), ranges }
}

/* ---------------------------------------------------------------- mmCIF */

const TOKEN = /'(?:[^']|'(?=\S))*'|"(?:[^"]|"(?=\S))*"|\S+/g

function unquote(t: string) {
  if ((t[0] === "'" && t.endsWith("'")) || (t[0] === '"' && t.endsWith('"'))) return t.slice(1, -1)
  return t
}

/** Returns every loop_ in the file keyed by category name (e.g. "_atom_site"). */
function cifLoops(text: string, wanted: string[]) {
  const lines = text.split(/\r?\n/)
  const out: Record<string, { fields: string[]; rows: string[][] }> = {}
  let i = 0
  while (i < lines.length) {
    if (lines[i].trim() !== 'loop_') {
      i++
      continue
    }
    i++
    const fields: string[] = []
    while (i < lines.length && lines[i].startsWith('_')) {
      fields.push(lines[i].trim())
      i++
    }
    const category = fields[0]?.split('.')[0] ?? ''
    const keep = wanted.includes(category)
    const rows: string[][] = []
    let buf: string[] = []
    while (i < lines.length) {
      const line = lines[i]
      const t = line.trim()
      if (t === 'loop_' || t.startsWith('_') || t.startsWith('data_') || t === '#') break
      if (keep) {
        if (line.startsWith(';')) {
          // multi-line text value
          const parts = [line.slice(1)]
          i++
          while (i < lines.length && !lines[i].startsWith(';')) parts.push(lines[i++])
          buf.push(parts.join(' '))
        } else {
          for (const m of line.matchAll(TOKEN)) buf.push(unquote(m[0]))
        }
        while (buf.length >= fields.length) {
          rows.push(buf.slice(0, fields.length))
          buf = buf.slice(fields.length)
        }
      }
      i++
    }
    if (keep) out[category] = { fields: fields.map((f) => f.split('.')[1]), rows }
  }
  return out
}

export function parseMmcif(text: string): { atoms: AtomRec[]; ranges: Range[] } {
  const loops = cifLoops(text, ['_atom_site', '_struct_conf', '_struct_sheet_range'])
  const atoms: AtomRec[] = []
  const site = loops['_atom_site']
  if (site) {
    const f = (n: string) => site.fields.indexOf(n)
    const iGroup = f('group_PDB')
    const iSym = f('type_symbol')
    const iName = f('auth_atom_id') >= 0 ? f('auth_atom_id') : f('label_atom_id')
    const iAlt = f('label_alt_id')
    const iRes = f('auth_comp_id') >= 0 ? f('auth_comp_id') : f('label_comp_id')
    const iChain = f('auth_asym_id') >= 0 ? f('auth_asym_id') : f('label_asym_id')
    const iSeq = f('auth_seq_id') >= 0 ? f('auth_seq_id') : f('label_seq_id')
    const iIns = f('pdbx_PDB_ins_code')
    const ix = f('Cartn_x')
    const iy = f('Cartn_y')
    const iz = f('Cartn_z')
    const iB = f('B_iso_or_equiv')
    const iModel = f('pdbx_PDB_model_num')
    let firstModel: string | null = null
    for (const r of site.rows) {
      if (iModel >= 0) {
        if (firstModel === null) firstModel = r[iModel]
        else if (r[iModel] !== firstModel) break
      }
      const alt = iAlt >= 0 ? r[iAlt] : '.'
      if (alt !== '.' && alt !== '?' && alt !== 'A' && alt !== '1') continue
      const name = r[iName]
      atoms.push({
        name,
        element: guessElement(name, iSym >= 0 ? r[iSym] : ''),
        resName: r[iRes],
        chain: r[iChain],
        resSeq: parseInt(r[iSeq]),
        iCode: iIns >= 0 && r[iIns] !== '?' && r[iIns] !== '.' ? r[iIns] : '',
        x: parseFloat(r[ix]),
        y: parseFloat(r[iy]),
        z: parseFloat(r[iz]),
        b: iB >= 0 ? parseFloat(r[iB]) || 0 : 0,
        hetero: r[iGroup] === 'HETATM',
      })
    }
  }
  const ranges: Range[] = []
  const conf = loops['_struct_conf']
  if (conf) {
    const f = (n: string) => conf.fields.indexOf(n)
    const iType = f('conf_type_id')
    const iChain = f('beg_auth_asym_id')
    const iBeg = f('beg_auth_seq_id')
    const iEnd = f('end_auth_seq_id')
    for (const r of conf.rows) {
      if (!String(r[iType]).toUpperCase().startsWith('HELX')) continue
      ranges.push({ chain: r[iChain], start: parseInt(r[iBeg]), end: parseInt(r[iEnd]), kind: 'helix' })
    }
  }
  const sheet = loops['_struct_sheet_range']
  if (sheet) {
    const f = (n: string) => sheet.fields.indexOf(n)
    const iChain = f('beg_auth_asym_id')
    const iBeg = f('beg_auth_seq_id')
    const iEnd = f('end_auth_seq_id')
    for (const r of sheet.rows) {
      ranges.push({ chain: r[iChain], start: parseInt(r[iBeg]), end: parseInt(r[iEnd]), kind: 'sheet' })
    }
  }
  return { atoms: atoms.filter((a) => Number.isFinite(a.x)), ranges }
}

/* ------------------------------------------------------ model building */

function dist(a: [number, number, number], b: [number, number, number]) {
  const dx = a[0] - b[0]
  const dy = a[1] - b[1]
  const dz = a[2] - b[2]
  return Math.sqrt(dx * dx + dy * dy + dz * dz)
}

/** Cheap CA-only secondary structure guess (used when the file has none). */
function assignFromCa(residues: Residue[]) {
  const n = residues.length
  const ss: SS[] = new Array(n).fill('coil')
  const ca = residues.map((r) => r.ca)
  for (let i = 0; i + 4 < n; i++) {
    const d3 = dist(ca[i], ca[i + 3])
    const d4 = dist(ca[i], ca[i + 4])
    if (d3 > 4.4 && d3 < 5.8 && d4 > 5.4 && d4 < 6.9) for (let k = i; k <= i + 4; k++) ss[k] = 'helix'
  }
  for (let i = 2; i + 2 < n; i++) {
    if (ss[i] === 'helix') continue
    if (dist(ca[i - 2], ca[i + 2]) < 11.5) continue
    // extended: look for a non-local partner strand
    for (let j = 0; j < n; j++) {
      if (Math.abs(i - j) < 4 || ss[j] === 'helix') continue
      if (dist(ca[i], ca[j]) < 5.4) {
        ss[i] = 'sheet'
        break
      }
    }
  }
  // drop very short runs
  const clean = (kind: SS, min: number) => {
    let s = 0
    while (s < n) {
      if (ss[s] !== kind) {
        s++
        continue
      }
      let e = s
      while (e + 1 < n && ss[e + 1] === kind) e++
      if (e - s + 1 < min) for (let k = s; k <= e; k++) ss[k] = 'coil'
      s = e + 1
    }
  }
  clean('helix', 4)
  clean('sheet', 3)
  residues.forEach((r, i) => (r.ss = ss[i]))
}

export function buildStructure(text: string): Structure {
  const isCif = /^\s*data_/m.test(text.slice(0, 2000)) && text.includes('_atom_site.')
  const { atoms, ranges } = isCif ? parseMmcif(text) : parsePdb(text)
  if (!atoms.length) throw new Error('No atoms found in structure file')

  const chainMap = new Map<string, Map<string, Residue>>()
  const ligandMap = new Map<string, Ligand>()
  // modified residues (e.g. MSE) are HETATM but belong to the chain: they carry a CA
  const polymerHet = new Set<string>()
  for (const a of atoms) if (a.hetero && a.name === 'CA' && a.element === 'C') polymerHet.add(`${a.chain}:${a.resSeq}:${a.resName}`)
  for (const a of atoms) {
    if (a.hetero) {
      if (WATER.has(a.resName)) continue
      if (!polymerHet.has(`${a.chain}:${a.resSeq}:${a.resName}`)) {
        const key = `${a.chain}:${a.resSeq}:${a.resName}`
        if (!ligandMap.has(key)) ligandMap.set(key, { resName: a.resName, atoms: [] })
        ligandMap.get(key)!.atoms.push(a)
        continue
      }
    }
    if (a.name !== 'CA' && a.name !== 'O') continue
    if (!chainMap.has(a.chain)) chainMap.set(a.chain, new Map())
    const residues = chainMap.get(a.chain)!
    const key = `${a.resSeq}${a.iCode}`
    let r = residues.get(key)
    if (!r) {
      r = { chain: a.chain, resSeq: a.resSeq, resName: a.resName, ca: [NaN, NaN, NaN], o: null, b: a.b, ss: 'coil' }
      residues.set(key, r)
    }
    if (a.name === 'CA') {
      r.ca = [a.x, a.y, a.z]
      r.b = a.b
    } else r.o = [a.x, a.y, a.z]
  }

  const chains: Chain[] = []
  for (const [id, residues] of chainMap) {
    const list = Array.from(residues.values()).filter((r) => Number.isFinite(r.ca[0]))
    if (list.length < 2) continue
    chains.push({ id, residues: list })
  }

  const hadSecondaryStructure = ranges.length > 0
  for (const chain of chains) {
    if (hadSecondaryStructure) {
      for (const r of chain.residues) {
        const hit = ranges.find((g) => g.chain === r.chain && r.resSeq >= g.start && r.resSeq <= g.end)
        r.ss = hit ? hit.kind : 'coil'
      }
    } else {
      assignFromCa(chain.residues)
    }
  }

  // ligands: keep small molecules only (skip lone ions? keep them, they look nice)
  const ligands = Array.from(ligandMap.values()).filter((l) => l.atoms.length <= 200)

  // centre + radius over CA + ligand atoms
  const pts: [number, number, number][] = []
  chains.forEach((c) => c.residues.forEach((r) => pts.push(r.ca)))
  ligands.forEach((l) => l.atoms.forEach((a) => pts.push([a.x, a.y, a.z])))
  if (!pts.length) atoms.forEach((a) => pts.push([a.x, a.y, a.z]))
  const center: [number, number, number] = [0, 0, 0]
  for (const p of pts) {
    center[0] += p[0]
    center[1] += p[1]
    center[2] += p[2]
  }
  center[0] /= pts.length
  center[1] /= pts.length
  center[2] /= pts.length
  // robust radius (95th percentile) so a floppy tail doesn't shrink the view
  const ds = pts.map((p) => dist(p, center)).sort((a, b) => a - b)
  const radius = Math.max(1, ds[Math.floor(ds.length * 0.95)] ?? 1)

  return {
    chains,
    ligands,
    atoms: atoms.filter((a) => !WATER.has(a.resName)),
    center,
    radius,
    residueCount: chains.reduce((s, c) => s + c.residues.length, 0),
    hadSecondaryStructure,
  }
}
