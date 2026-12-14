import * as THREE from 'three'
import type { Chain, Residue, Structure } from './structure'

export type ColorMode = 'spectrum' | 'chain' | 'plddt' | 'ss'

const SPECTRUM = ['#00e5ff', '#4f8dff', '#9b6bff', '#ff4fd8'].map((c) => new THREE.Color(c))
const CHAIN_COLORS = ['#00e5ff', '#ff4fd8', '#ffd166', '#7cff9b', '#9b6bff', '#ff8a5c', '#5cf0ff', '#f5f5ff'].map(
  (c) => new THREE.Color(c),
)
const SS_COLORS = { helix: new THREE.Color('#ff4fd8'), sheet: new THREE.Color('#ffd166'), coil: new THREE.Color('#7fdbff') }

/* On a white page neon tints wash out: deeper, saturated inks keep the same hue order. */
const SPECTRUM_LIGHT = ['#0096c7', '#2f5bea', '#7b2ff7', '#e0218a'].map((c) => new THREE.Color(c))
const CHAIN_COLORS_LIGHT = ['#0096c7', '#e0218a', '#f08c00', '#12a150', '#7b2ff7', '#e8590c', '#1c7ed6', '#495057'].map(
  (c) => new THREE.Color(c),
)
const SS_COLORS_LIGHT = { helix: new THREE.Color('#e0218a'), sheet: new THREE.Color('#f08c00'), coil: new THREE.Color('#1c9ec2') }

export function plddtColor(b: number) {
  if (b >= 90) return new THREE.Color('#0053d6')
  if (b >= 70) return new THREE.Color('#65cbf3')
  if (b >= 50) return new THREE.Color('#ffdb13')
  return new THREE.Color('#ff7d45')
}

function spectrum(t: number, light = false) {
  const pal = light ? SPECTRUM_LIGHT : SPECTRUM
  const x = Math.min(0.9999, Math.max(0, t)) * (pal.length - 1)
  const i = Math.floor(x)
  return pal[i].clone().lerp(pal[i + 1], x - i)
}

export function residueColor(mode: ColorMode, r: Residue, i: number, n: number, chainIndex: number, light = false) {
  switch (mode) {
    case 'plddt':
      return plddtColor(r.b)
    case 'chain': {
      const pal = light ? CHAIN_COLORS_LIGHT : CHAIN_COLORS
      return pal[chainIndex % pal.length].clone()
    }
    case 'ss':
      return (light ? SS_COLORS_LIGHT : SS_COLORS)[r.ss].clone()
    default:
      return spectrum(n > 1 ? i / (n - 1) : 0, light)
  }
}

/** Split a chain where consecutive CA atoms are too far apart (missing residues). */
function segments(chain: Chain) {
  const out: Residue[][] = []
  let cur: Residue[] = []
  for (const r of chain.residues) {
    const prev = cur[cur.length - 1]
    if (prev) {
      const d = Math.hypot(prev.ca[0] - r.ca[0], prev.ca[1] - r.ca[1], prev.ca[2] - r.ca[2])
      if (d > 4.3) {
        if (cur.length > 1) out.push(cur)
        cur = []
      }
    }
    cur.push(r)
  }
  if (cur.length > 1) out.push(cur)
  return out
}

type Dims = { w: number; t: number; sq: number }
const DIMS: Record<string, Dims> = {
  coil: { w: 0.34, t: 0.34, sq: 2 },
  helix: { w: 1.35, t: 0.28, sq: 2 },
  sheet: { w: 1.25, t: 0.3, sq: 5 },
}

/**
 * Build a smooth cartoon (tube / ribbon / arrow) mesh in structure-local
 * coordinates (already centred). Adds an `aProgress` attribute (0→1 along the
 * global residue order) used by the shader for the build-in animation.
 */
export function buildCartoon(structure: Structure, mode: ColorMode, light = false) {
  const residuesTotal = Math.max(1, structure.residueCount)
  const sub = residuesTotal > 6000 ? 3 : residuesTotal > 2500 ? 5 : 8
  const radial = residuesTotal > 6000 ? 6 : 10
  const [cx, cy, cz] = structure.center

  const positions: number[] = []
  const colors: number[] = []
  const progress: number[] = []
  const indices: number[] = []

  let globalIndex = 0
  structure.chains.forEach((chain, chainIndex) => {
    const n = chain.residues.length
    const indexInChain = new Map<Residue, number>()
    chain.residues.forEach((r, i) => indexInChain.set(r, i))
    for (const seg of segments(chain)) {
      const pts = seg.map((r) => new THREE.Vector3(r.ca[0] - cx, r.ca[1] - cy, r.ca[2] - cz))
      // guide vectors from CA→O, made continuous
      const guides: THREE.Vector3[] = []
      for (let i = 0; i < seg.length; i++) {
        const r = seg[i]
        let g: THREE.Vector3
        if (r.o) g = new THREE.Vector3(r.o[0] - cx, r.o[1] - cy, r.o[2] - cz).sub(pts[i])
        else {
          const a = pts[Math.max(0, i - 1)]
          const b = pts[Math.min(pts.length - 1, i + 1)]
          g = a.clone().add(b).multiplyScalar(0.5).sub(pts[i])
        }
        if (g.lengthSq() < 1e-6) g.set(0, 1, 0)
        g.normalize()
        if (i > 0 && g.dot(guides[i - 1]) < 0) g.negate()
        guides.push(g)
      }
      const curve = new THREE.CatmullRomCurve3(pts, false, 'centripetal')
      const samples = (seg.length - 1) * sub + 1
      // per-sample dims (smoothed)
      const raw: Dims[] = []
      for (let s = 0; s < samples; s++) {
        const ri = Math.min(seg.length - 1, Math.round(s / sub))
        const r = seg[ri]
        const d = { ...DIMS[r.ss] }
        if (r.ss === 'sheet') {
          const next = seg[ri + 1]
          const isEnd = !next || next.ss !== 'sheet'
          if (isEnd) {
            // arrow head across the last residue
            const local = s / sub - (ri - 0.5)
            const k = Math.min(1, Math.max(0, local))
            d.w = THREE.MathUtils.lerp(2.0, 0.34, k)
          }
        }
        raw.push(d)
      }
      const dims = raw.map((d, s) => {
        if (seg[Math.min(seg.length - 1, Math.round(s / sub))].ss === 'sheet') return d
        let w = 0
        let t = 0
        let c = 0
        for (let k = -sub; k <= sub; k++) {
          const o = raw[Math.min(samples - 1, Math.max(0, s + k))]
          w += o.w
          t += o.t
          c++
        }
        return { w: w / c, t: t / c, sq: d.sq }
      })

      const base = positions.length / 3
      const P = new THREE.Vector3()
      const T = new THREE.Vector3()
      const N = new THREE.Vector3()
      const B = new THREE.Vector3()
      for (let s = 0; s < samples; s++) {
        const u = s / (samples - 1)
        curve.getPoint(u, P)
        curve.getTangent(u, T).normalize()
        const fi = s / sub
        const i0 = Math.floor(fi)
        const i1 = Math.min(seg.length - 1, i0 + 1)
        N.copy(guides[i0]).lerp(guides[i1], fi - i0)
        // orthogonalise against tangent
        N.sub(T.clone().multiplyScalar(N.dot(T))).normalize()
        B.crossVectors(T, N).normalize()
        const d = dims[s]
        const ri = Math.min(seg.length - 1, Math.round(fi))
        const res = seg[ri]
        const col = residueColor(mode, res, indexInChain.get(res) ?? 0, n, chainIndex, light)
        const prog = (globalIndex + fi) / residuesTotal
        for (let k = 0; k < radial; k++) {
          const a = (k / radial) * Math.PI * 2
          const ca = Math.cos(a)
          const sa = Math.sin(a)
          const e = 2 / d.sq
          const x = Math.sign(ca) * Math.pow(Math.abs(ca), e) * d.w * 0.5
          const y = Math.sign(sa) * Math.pow(Math.abs(sa), e) * d.t * 0.5
          positions.push(P.x + N.x * x + B.x * y, P.y + N.y * x + B.y * y, P.z + N.z * x + B.z * y)
          colors.push(col.r, col.g, col.b)
          progress.push(prog)
        }
      }
      for (let s = 0; s < samples - 1; s++) {
        for (let k = 0; k < radial; k++) {
          const a = base + s * radial + k
          const b = base + s * radial + ((k + 1) % radial)
          const c = base + (s + 1) * radial + k
          const d = base + (s + 1) * radial + ((k + 1) % radial)
          indices.push(a, c, b, b, c, d)
        }
      }
      globalIndex += seg.length
    }
  })

  const geom = new THREE.BufferGeometry()
  geom.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3))
  geom.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3))
  geom.setAttribute('aProgress', new THREE.Float32BufferAttribute(progress, 1))
  geom.setIndex(indices)
  geom.computeVertexNormals()
  geom.computeBoundingSphere()
  return geom
}

export const ELEMENT_COLORS: Record<string, string> = {
  C: '#9fe8ff',
  N: '#5b7cff',
  O: '#ff4f6d',
  S: '#ffd166',
  P: '#ff9f43',
  FE: '#ff7a45',
  ZN: '#a0a0ff',
  MG: '#7cff9b',
  CA: '#d0d0ff',
  CL: '#7cff9b',
  NA: '#b48cff',
  K: '#b48cff',
}

/* CPK-like but darker, for a white page */
const ELEMENT_COLORS_LIGHT: Record<string, string> = {
  C: '#5c6670',
  N: '#2f5bea',
  O: '#e03131',
  S: '#e8a400',
  P: '#e8590c',
  FE: '#d9480f',
  ZN: '#5f3dc4',
  MG: '#12a150',
  CA: '#868e96',
  CL: '#12a150',
  NA: '#7b2ff7',
  K: '#7b2ff7',
}

export function elementColor(el: string, light = false) {
  const e = el.toUpperCase()
  if (light) return new THREE.Color(ELEMENT_COLORS_LIGHT[e] ?? '#495057')
  return new THREE.Color(ELEMENT_COLORS[e] ?? '#e6e6ff')
}
