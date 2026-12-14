import { Canvas, useFrame } from '@react-three/fiber'
import { Html, OrbitControls } from '@react-three/drei'
import { useMemo, useRef, useState } from 'react'
import * as THREE from 'three'
import type { Finding } from '../api'

/**
 * Procedural 3D eukaryotic cell (three.js, no external model, so no licence to track).
 * Organelles light up by the number of findings localized to them; hover or pick one to see
 * which proteins were reported there.
 */

type CompId = 'plasma_membrane' | 'nucleus' | 'er' | 'golgi' | 'mitochondria' | 'vesicles' | 'cytoplasm' | 'cilia'

const COMPS: Array<{ id: CompId; label: string; color: string }> = [
  { id: 'plasma_membrane', label: 'Plasma membrane', color: '#38e8ff' },
  { id: 'nucleus', label: 'Nucleus', color: '#9b6bff' },
  { id: 'er', label: 'Endoplasmic reticulum', color: '#4fa3ff' },
  { id: 'golgi', label: 'Golgi', color: '#ffd166' },
  { id: 'mitochondria', label: 'Mitochondria', color: '#ff7a59' },
  { id: 'vesicles', label: 'Vesicles / endosomes', color: '#ff4fd8' },
  { id: 'cilia', label: 'Cilium', color: '#7dffb3' },
  { id: 'cytoplasm', label: 'Cytoplasm', color: '#8fb8c8' },
]

export function compartmentKey(subcellular: string): CompId | null {
  const t = (subcellular || '').toLowerCase()
  if (!t.trim()) return null
  if (/mitochondri/.test(t)) return 'mitochondria'
  if (/golgi|\btgn\b/.test(t)) return 'golgi'
  if (/endoplasmic|reticulum|\ber\b|sarcoplasmic/.test(t)) return 'er'
  if (/nucle(us|ar|oplasm|olus)|nuclear envelope/.test(t)) return 'nucleus'
  if (/vesic|endosom|lysosom|exosom|granule|autophag|secretory/.test(t)) return 'vesicles'
  if (/cili|flagell/.test(t)) return 'cilia'
  if (/membrane|surface|plasmalemma|sarcolemm|dendrit|axon|soma|synap|apical|basolateral|raft|caveol|junction|node/.test(t))
    return 'plasma_membrane'
  if (/cytoplasm|cytosol|intracellular|perinuclear/.test(t)) return 'cytoplasm'
  return null
}

/* ------------------------------------------------------------- helpers */

function rand(seed: number) {
  let s = seed
  return () => {
    s = (s * 16807) % 2147483647
    return (s - 1) / 2147483646
  }
}

/** Sphere with a gentle organic wobble. */
function blobGeometry(r: number, amp: number, seed: number, detail = 48) {
  const g = new THREE.SphereGeometry(r, detail, detail)
  const p = g.attributes.position as THREE.BufferAttribute
  const v = new THREE.Vector3()
  for (let i = 0; i < p.count; i++) {
    v.fromBufferAttribute(p, i)
    const n = v.clone().normalize()
    const w =
      Math.sin(n.x * 3.1 + seed) * Math.cos(n.y * 2.7 + seed * 0.7) * 0.6 +
      Math.sin(n.z * 4.3 + n.x * 1.7 + seed * 1.3) * 0.4
    v.addScaledVector(n, w * amp)
    p.setXYZ(i, v.x, v.y, v.z)
  }
  g.computeVertexNormals()
  return g
}

function useMembraneMaterial() {
  return useMemo(
    () =>
      new THREE.ShaderMaterial({
        uniforms: { uColor: { value: new THREE.Color('#38e8ff') }, uHot: { value: 0 }, uTime: { value: 0 } },
        vertexShader: /* glsl */ `
          varying vec3 vN; varying vec3 vV; varying vec3 vP;
          void main() {
            vN = normalize(normalMatrix * normal);
            vec4 mv = modelViewMatrix * vec4(position, 1.0);
            vV = -mv.xyz; vP = position;
            gl_Position = projectionMatrix * mv;
          }`,
        fragmentShader: /* glsl */ `
          uniform vec3 uColor; uniform float uHot; uniform float uTime;
          varying vec3 vN; varying vec3 vV; varying vec3 vP;
          void main() {
            float f = pow(1.0 - abs(dot(normalize(vN), normalize(vV))), 2.0);
            float cells = smoothstep(0.92, 1.0, sin(vP.x * 18.0) * sin(vP.y * 18.0) * sin(vP.z * 18.0) + 0.6) * 0.15;
            float pulse = uHot * (0.75 + 0.25 * sin(uTime * 2.4));
            vec3 col = uColor * (f * (1.0 + pulse * 1.6) + cells + 0.03);
            gl_FragColor = vec4(col, clamp(f * (0.75 + pulse * 0.4) + cells * 0.5 + 0.04, 0.0, 1.0));
          }`,
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
        side: THREE.DoubleSide,
      }),
    [],
  )
}

type PartProps = {
  id: CompId
  count: number
  max: number
  active: CompId | null
  onHover: (id: CompId | null) => void
  onPick: (id: CompId) => void
}

function partMaterial(color: string) {
  return new THREE.MeshPhysicalMaterial({
    color,
    roughness: 0.35,
    metalness: 0.05,
    clearcoat: 0.6,
    transparent: true,
    opacity: 0.9,
    emissive: new THREE.Color(color),
    emissiveIntensity: 0.05,
  })
}

/** Shared glow logic: hot compartments pulse, the active one brightens, others dim when one is active. */
function useGlow(mats: THREE.Material[], { id, count, max, active }: PartProps) {
  useFrame((s) => {
    const hot = count > 0
    const strength = hot ? 0.35 + 0.9 * Math.min(1, count / Math.max(1, max)) : 0.03
    const pulse = hot ? 0.75 + 0.25 * Math.sin(s.clock.elapsedTime * 2.4) : 1
    const isActive = active === id
    const dim = active && !isActive ? 0.25 : 1
    for (const m of mats as THREE.MeshPhysicalMaterial[]) {
      m.emissiveIntensity = (isActive ? strength + 0.6 : strength) * pulse * dim
      m.opacity = (hot || isActive ? 0.95 : 0.55) * (active && !isActive ? 0.5 : 1)
    }
  })
}

function events(p: PartProps) {
  return {
    onPointerOver: (e: { stopPropagation: () => void }) => {
      e.stopPropagation()
      p.onHover(p.id)
      document.body.style.cursor = 'pointer'
    },
    onPointerOut: () => {
      p.onHover(null)
      document.body.style.cursor = ''
    },
    onClick: (e: { stopPropagation: () => void }) => {
      e.stopPropagation()
      p.onPick(p.id)
    },
  }
}

/* ------------------------------------------------------------ organelles */

function Nucleus(p: PartProps) {
  const geo = useMemo(() => blobGeometry(0.78, 0.04, 2.1), [])
  const mats = useMemo(() => [partMaterial('#9b6bff'), partMaterial('#5b3bb8')], [])
  const pores = useMemo(() => {
    const r = rand(7)
    return Array.from({ length: 70 }, () => {
      const v = new THREE.Vector3(r() - 0.5, r() - 0.5, r() - 0.5).normalize().multiplyScalar(0.8)
      return v
    })
  }, [])
  useGlow(mats, p)
  return (
    <group position={[-0.25, -0.05, 0]} {...events(p)}>
      <mesh geometry={geo} material={mats[0]} />
      <mesh position={[0.18, 0.15, 0.2]} material={mats[1]}>
        <sphereGeometry args={[0.24, 24, 24]} />
      </mesh>
      {pores.map((v, i) => (
        <mesh key={i} position={v}>
          <sphereGeometry args={[0.025, 6, 6]} />
          <meshBasicMaterial color="#d9c8ff" transparent opacity={0.6} />
        </mesh>
      ))}
    </group>
  )
}

function ER(p: PartProps) {
  const mats = useMemo(() => [partMaterial('#4fa3ff')], [])
  const tubes = useMemo(() => {
    const out: THREE.TubeGeometry[] = []
    for (let k = 0; k < 7; k++) {
      const pts: THREE.Vector3[] = []
      const R = 0.98 + k * 0.07
      const tilt = (k - 3) * 0.32
      for (let i = 0; i <= 40; i++) {
        const a = (i / 40) * Math.PI * 1.35 + 2.3 + k * 0.15
        const wob = 0.07 * Math.sin(a * 7 + k)
        pts.push(new THREE.Vector3(Math.cos(a) * (R + wob), tilt * 0.55 + 0.1 * Math.sin(a * 5 + k), Math.sin(a) * (R + wob)))
      }
      out.push(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 120, 0.035, 8, false))
    }
    return out
  }, [])
  useGlow(mats, p)
  return (
    <group position={[-0.25, -0.05, 0]} {...events(p)}>
      {tubes.map((g, i) => (
        <mesh key={i} geometry={g} material={mats[0]} />
      ))}
    </group>
  )
}

function Golgi(p: PartProps) {
  const mats = useMemo(() => [partMaterial('#ffd166')], [])
  const stacks = useMemo(
    () =>
      Array.from({ length: 5 }, (_, i) => {
        const g = new THREE.TorusGeometry(0.42 - i * 0.035, 0.032, 8, 48, Math.PI * (0.95 - i * 0.06))
        g.scale(1, 1, 2.2)
        return g
      }),
    [],
  )
  useGlow(mats, p)
  return (
    <group position={[1.05, 0.45, 0.25]} rotation={[0.4, 0.2, -0.9]} {...events(p)}>
      {stacks.map((g, i) => (
        <mesh key={i} geometry={g} material={mats[0]} position={[i * 0.075, 0, 0]} />
      ))}
      {[0, 1, 2, 3].map((i) => (
        <mesh key={`v${i}`} material={mats[0]} position={[0.42 + i * 0.03, (i % 2 ? 1 : -1) * 0.35, 0.1 * i]}>
          <sphereGeometry args={[0.04, 12, 12]} />
        </mesh>
      ))}
    </group>
  )
}

function Mitochondria(p: PartProps) {
  const mats = useMemo(() => [partMaterial('#ff7a59'), partMaterial('#ffb199')], [])
  const items = useMemo(() => {
    const r = rand(11)
    const out: Array<{ pos: THREE.Vector3; rot: THREE.Euler; len: number }> = []
    while (out.length < 9) {
      const v = new THREE.Vector3(r() * 3.4 - 1.7, r() * 2.4 - 1.2, r() * 2.6 - 1.3)
      const shell = Math.hypot(v.x / 1.9, v.y / 1.55, v.z / 1.7)
      if (shell < 0.62 || shell > 0.9) continue
      if (v.distanceTo(new THREE.Vector3(1.05, 0.45, 0.25)) < 0.6) continue
      out.push({ pos: v, rot: new THREE.Euler(r() * 3, r() * 3, r() * 3), len: 0.25 + r() * 0.2 })
    }
    return out
  }, [])
  useGlow(mats, p)
  return (
    <group {...events(p)}>
      {items.map((m, i) => (
        <group key={i} position={m.pos} rotation={m.rot}>
          <mesh material={mats[0]}>
            <capsuleGeometry args={[0.1, m.len, 6, 16]} />
          </mesh>
          {[-1, 0, 1].map((k) => (
            <mesh key={k} material={mats[1]} position={[0, (k * m.len) / 3, 0]} rotation={[Math.PI / 2, 0, 0]}>
              <torusGeometry args={[0.075, 0.012, 6, 16]} />
            </mesh>
          ))}
        </group>
      ))}
    </group>
  )
}

function Vesicles(p: PartProps) {
  const mats = useMemo(() => [partMaterial('#ff4fd8')], [])
  const items = useMemo(() => {
    const r = rand(23)
    return Array.from({ length: 22 }, () => {
      const v = new THREE.Vector3(r() - 0.5, r() - 0.5, r() - 0.5).normalize()
      const k = 0.7 + r() * 0.22
      return { pos: new THREE.Vector3(v.x * 1.9 * k, v.y * 1.55 * k, v.z * 1.7 * k), s: 0.05 + r() * 0.07 }
    })
  }, [])
  useGlow(mats, p)
  return (
    <group {...events(p)}>
      {items.map((v, i) => (
        <mesh key={i} position={v.pos} material={mats[0]}>
          <sphereGeometry args={[v.s, 14, 14]} />
        </mesh>
      ))}
    </group>
  )
}

function Cilium(p: PartProps) {
  const mats = useMemo(() => [partMaterial('#7dffb3')], [])
  const geo = useMemo(() => {
    const pts = [0, 1, 2, 3, 4].map((i) => new THREE.Vector3(0.05 * Math.sin(i), 1.45 + i * 0.18, 0.08 * Math.cos(i * 1.3)))
    return new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 40, 0.035, 8, false)
  }, [])
  useGlow(mats, p)
  return (
    <group position={[-0.35, 0, 0]} rotation={[0, 0, 0.25]} {...events(p)}>
      <mesh geometry={geo} material={mats[0]} />
    </group>
  )
}

function Membrane(p: PartProps & { channels: number }) {
  const geo = useMemo(() => {
    const g = blobGeometry(1, 0.035, 5.3, 64)
    g.scale(1.9, 1.55, 1.7)
    return g
  }, [])
  const mat = useMembraneMaterial()
  const dots = useMemo(() => {
    const r = rand(31)
    return Array.from({ length: 160 }, () => {
      const v = new THREE.Vector3(r() - 0.5, r() - 0.5, r() - 0.5).normalize()
      return new THREE.Vector3(v.x * 1.9, v.y * 1.55, v.z * 1.7)
    })
  }, [])
  useFrame((s) => {
    mat.uniforms.uTime.value = s.clock.elapsedTime
    const hot = p.count > 0 ? 0.4 + 0.6 * Math.min(1, p.count / Math.max(1, p.max)) : 0
    mat.uniforms.uHot.value = p.active === p.id ? Math.max(hot, 0.8) : p.active ? hot * 0.3 : hot
  })
  const shown = p.count > 0 || p.active === p.id
  return (
    // not raycastable: the shell would block clicks on the organelles inside (use the legend)
    <group>
      <mesh geometry={geo} material={mat} raycast={() => null} />
      {/* embedded proteins: shown when the membrane holds findings */}
      {shown &&
        dots.slice(0, Math.min(dots.length, 40 + p.channels * 12)).map((v, i) => (
          <mesh key={i} position={v}>
            <sphereGeometry args={[0.03, 8, 8]} />
            <meshBasicMaterial color="#e9fbff" />
          </mesh>
        ))}
    </group>
  )
}

function Cytoplasm({ count, active }: { count: number; active: CompId | null }) {
  const ref = useRef<THREE.Points>(null)
  const geo = useMemo(() => {
    const r = rand(41)
    const pos = new Float32Array(900 * 3)
    for (let i = 0; i < 900; i++) {
      const v = new THREE.Vector3(r() - 0.5, r() - 0.5, r() - 0.5).normalize().multiplyScalar(Math.cbrt(r()) * 0.92)
      pos.set([v.x * 1.9, v.y * 1.55, v.z * 1.7], i * 3)
    }
    const g = new THREE.BufferGeometry()
    g.setAttribute('position', new THREE.BufferAttribute(pos, 3))
    return g
  }, [])
  useFrame((s) => {
    if (!ref.current) return
    const m = ref.current.material as THREE.PointsMaterial
    m.opacity = (count || active === 'cytoplasm' ? 0.55 : 0.18) * (0.85 + 0.15 * Math.sin(s.clock.elapsedTime * 2))
  })
  return (
    <points ref={ref} geometry={geo}>
      <pointsMaterial color="#8fd8ff" size={0.025} transparent opacity={0.2} depthWrite={false} />
    </points>
  )
}

/* ---------------------------------------------------------------- scene */

function Scene({
  counts,
  max,
  active,
  setHover,
  onPick,
}: {
  counts: Record<CompId, number>
  max: number
  active: CompId | null
  setHover: (id: CompId | null) => void
  onPick: (id: CompId) => void
}) {
  const base = { max, active, onHover: setHover, onPick }
  const label = active ? COMPS.find((c) => c.id === active) : null
  const anchors: Record<CompId, [number, number, number]> = {
    plasma_membrane: [0, 1.62, 0],
    nucleus: [-0.25, 0.1, 0.8],
    er: [-1.1, -0.4, 0.6],
    golgi: [1.05, 0.75, 0.25],
    mitochondria: [0.9, -0.9, 0.6],
    vesicles: [1.4, -0.3, 0.7],
    cilia: [-0.75, 2.2, 0],
    cytoplasm: [0.6, -0.2, 1.2],
  }
  return (
    <>
      <ambientLight intensity={0.35} />
      <directionalLight position={[3, 4, 5]} intensity={1.4} />
      <pointLight position={[-3, -2, 2]} intensity={6} color="#9b6bff" />
      <Cytoplasm count={counts.cytoplasm} active={active} />
      <Nucleus id="nucleus" count={counts.nucleus} {...base} />
      <ER id="er" count={counts.er} {...base} />
      <Golgi id="golgi" count={counts.golgi} {...base} />
      <Mitochondria id="mitochondria" count={counts.mitochondria} {...base} />
      <Vesicles id="vesicles" count={counts.vesicles} {...base} />
      <Cilium id="cilia" count={counts.cilia} {...base} />
      <Membrane id="plasma_membrane" count={counts.plasma_membrane} channels={counts.plasma_membrane} {...base} />
      {label && (
        <Html position={anchors[label.id]} center style={{ pointerEvents: 'none' }} zIndexRange={[10, 0]}>
          <div className="cell-tag">
            {label.label}
            {counts[label.id] ? <b>{counts[label.id]}</b> : null}
          </div>
        </Html>
      )}
    </>
  )
}

export function CellView({ findings }: { findings: Finding[] }) {
  const [hover, setHover] = useState<CompId | null>(null)
  const [picked, setPicked] = useState<CompId | null>(null)
  const active = hover ?? picked

  const { counts, byComp, unplaced } = useMemo(() => {
    const counts = Object.fromEntries(COMPS.map((c) => [c.id, 0])) as Record<CompId, number>
    const byComp: Partial<Record<CompId, Finding[]>> = {}
    const unplaced: Finding[] = []
    for (const f of findings) {
      const k = compartmentKey(f.subcellular)
      if (!k) {
        unplaced.push(f)
        continue
      }
      counts[k] += 1
      ;(byComp[k] ??= []).push(f)
    }
    return { counts, byComp, unplaced }
  }, [findings])
  const max = Math.max(1, ...Object.values(counts))
  // Hover only highlights; the list below changes on click, so the panel never jumps while the mouse moves.
  const list = picked ? (byComp[picked] ?? []) : findings
  const hoverDef = hover ? COMPS.find((c) => c.id === hover) : null

  return (
    <div className="cell-shell">
      <div className="cell-3d">
        <Canvas camera={{ position: [0, 0.6, 5.2], fov: 42 }} dpr={[1, 2]} gl={{ antialias: true, alpha: true }}>
          <Scene counts={counts} max={max} active={active} setHover={setHover} onPick={(id) => setPicked(picked === id ? null : id)} />
          <OrbitControls enablePan={false} enableZoom={false} autoRotate={!active} autoRotateSpeed={0.8} />
        </Canvas>
        <div className="cell-hint muted xs">Drag to rotate · click an organelle</div>
      </div>
      <div className="cell-legend">
        {COMPS.map((c) => (
          <button
            key={c.id}
            className={`${counts[c.id] ? 'lit' : ''} ${picked === c.id ? 'on' : ''}`}
            onClick={() => setPicked(picked === c.id ? null : c.id)}
            onMouseEnter={() => setHover(c.id)}
            onMouseLeave={() => setHover(null)}
          >
            <i style={{ background: c.color }} />
            {c.label}
            {counts[c.id] ? <b>{counts[c.id]}</b> : null}
          </button>
        ))}
      </div>
      <div className="cell-status xs">
        {hoverDef ? (
          <>
            <i style={{ background: hoverDef.color }} />
            {hoverDef.label}: {counts[hoverDef.id] ? `${counts[hoverDef.id]} finding${counts[hoverDef.id] === 1 ? '' : 's'}, click to list` : 'no findings'}
          </>
        ) : picked ? (
          <span className="muted">Showing {COMPS.find((c) => c.id === picked)?.label}. Click it again to show all.</span>
        ) : (
          <span className="muted">Showing all findings. Click an organelle to filter.</span>
        )}
      </div>
      <ul className="cell-list">
        {list.slice(0, 10).map((f, i) => (
          <li key={`${f.protein.name}-${i}`}>
            <strong>{f.protein.name}</strong>
            <span>
              {f.cell_type || 'cell'} · {f.subcellular || 'compartment not stated'}
            </span>
          </li>
        ))}
        {picked && !list.length && <li className="muted">No findings in this compartment.</li>}
        {!picked && unplaced.length > 0 && (
          <li className="muted xs">{unplaced.length} finding(s) did not name a compartment.</li>
        )}
      </ul>
    </div>
  )
}
