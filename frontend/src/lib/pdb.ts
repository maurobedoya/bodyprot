export type Atom = { x: number; y: number; z: number; element: string; resName: string; resSeq: number }

/** Parse PDB text into CA backbone atoms (fast, pretty enough for hero viz). */
export function parseCaAtoms(pdbText: string): Atom[] {
  const atoms: Atom[] = []
  for (const line of pdbText.split(/\r?\n/)) {
    if (!line.startsWith('ATOM')) continue
    const name = line.slice(12, 16).trim()
    if (name !== 'CA') continue
    const x = Number(line.slice(30, 38))
    const y = Number(line.slice(38, 46))
    const z = Number(line.slice(46, 54))
    if (Number.isNaN(x) || Number.isNaN(y) || Number.isNaN(z)) continue
    atoms.push({
      x,
      y,
      z,
      element: 'C',
      resName: line.slice(17, 20).trim(),
      resSeq: Number(line.slice(22, 26)) || atoms.length,
    })
  }
  return atoms
}

export function centerAtoms(atoms: Atom[]): Atom[] {
  if (!atoms.length) return atoms
  const cx = atoms.reduce((s, a) => s + a.x, 0) / atoms.length
  const cy = atoms.reduce((s, a) => s + a.y, 0) / atoms.length
  const cz = atoms.reduce((s, a) => s + a.z, 0) / atoms.length
  return atoms.map((a) => ({ ...a, x: a.x - cx, y: a.y - cy, z: a.z - cz }))
}
