import { Canvas, useFrame } from '@react-three/fiber'
import { OrbitControls } from '@react-three/drei'
import { useEffect, useMemo, useRef, useState } from 'react'
import * as THREE from 'three'
import { buildCartoon, elementColor, type ColorMode } from '../lib/cartoon'
import { makeHoloMaterial } from '../lib/holo'
import {
  fetchStructureText,
  fetchViaBackend,
  pdbEntryInfo,
  resolveProtein,
  type ProteinInfo,
  type StructureOption,
} from '../lib/sources'
import { buildStructure, type Structure } from '../lib/structure'
import { bodyInk, useTheme } from '../lib/theme'
import { Bloom, Dust, HoloBase } from './fx'

const TARGET_RADIUS = 5.2
const textCache = new Map<string, string>()

type Style = 'cartoon' | 'atoms'

/* ------------------------------------------------------------ 3D parts */

function Molecule({
  structure,
  color,
  style,
  playKey,
}: {
  structure: Structure
  color: ColorMode
  style: Style
  playKey: number
}) {
  const light = useTheme() === 'light'
  const scale = TARGET_RADIUS / Math.max(structure.radius, 8)
  const geom = useMemo(() => buildCartoon(structure, color, light), [structure, color, light])
  const holo = useMemo(() => makeHoloMaterial({ reveal: true }), [])
  useEffect(() => {
    holo.uniforms.uLight.value = light ? 1 : 0
    holo.material.roughness = light ? 0.45 : 0.32
    holo.material.metalness = light ? 0.05 : 0.15
  }, [holo, light])
  const reveal = useRef(0)
  const group = useRef<THREE.Group>(null)

  useEffect(() => {
    reveal.current = 0
  }, [structure, playKey])
  useEffect(() => () => geom.dispose(), [geom])

  // "+ Atoms": every heavy atom as a small instanced sphere
  const atomMesh = useMemo(() => {
    const [cx, cy, cz] = structure.center
    const heavy = structure.atoms.filter((a) => a.element !== 'H' && !a.hetero).slice(0, 80000)
    const mesh = new THREE.InstancedMesh(
      new THREE.IcosahedronGeometry(0.5, 1),
      new THREE.MeshStandardMaterial({ roughness: 0.35, metalness: 0.1, emissive: light ? '#000000' : '#0b1820' }),
      heavy.length,
    )
    const m = new THREE.Matrix4()
    heavy.forEach((a, i) => {
      m.makeTranslation(a.x - cx, a.y - cy, a.z - cz)
      mesh.setMatrixAt(i, m)
      mesh.setColorAt(i, elementColor(a.element, light))
    })
    mesh.scale.setScalar(0.0001)
    return mesh
  }, [structure, light])
  useEffect(
    () => () => {
      atomMesh.geometry.dispose()
      ;(atomMesh.material as THREE.Material).dispose()
    },
    [atomMesh],
  )
  const atomScale = useRef(0)

  const ligandMesh = useMemo(() => {
    const atoms = structure.ligands.flatMap((l) => l.atoms).filter((a) => a.element !== 'H')
    if (!atoms.length) return null
    const [cx, cy, cz] = structure.center
    const mesh = new THREE.InstancedMesh(
      new THREE.SphereGeometry(0.62, 16, 12),
      new THREE.MeshStandardMaterial({ roughness: 0.25, metalness: 0.2, emissive: light ? '#000000' : '#1d2c38' }),
      atoms.length,
    )
    const m = new THREE.Matrix4()
    atoms.forEach((a, i) => {
      m.makeTranslation(a.x - cx, a.y - cy, a.z - cz)
      mesh.setMatrixAt(i, m)
      mesh.setColorAt(i, elementColor(a.element, light))
    })
    mesh.scale.setScalar(0)
    return mesh
  }, [structure, light])

  useFrame((state, dt) => {
    reveal.current = Math.min(1.05, reveal.current + dt / 2.6)
    const t = reveal.current
    const eased = 1 - Math.pow(1 - Math.min(1, t), 3)
    holo.uniforms.uReveal.value = t >= 1.05 ? 2 : eased * 1.02
    holo.uniforms.uScanY.value = Math.sin(state.clock.elapsedTime * 0.6) * (TARGET_RADIUS + 1)
    holo.uniforms.uTime.value = state.clock.elapsedTime
    const goal = style === 'atoms' && t > 0.9 ? 1 : 0
    atomScale.current += (goal - atomScale.current) * (1 - Math.exp(-dt * 5))
    atomMesh.scale.setScalar(Math.max(0.0001, atomScale.current))
    atomMesh.visible = atomScale.current > 0.01
    if (ligandMesh) ligandMesh.scale.setScalar(Math.max(0.0001, Math.min(1, (t - 0.85) * 5)))
    if (group.current) group.current.position.y = Math.sin(state.clock.elapsedTime * 0.8) * 0.12
  })

  return (
    <group ref={group}>
      <group scale={scale}>
        <mesh geometry={geom} material={holo.material} />
        <primitive object={atomMesh} />
        {ligandMesh && <primitive object={ligandMesh} />}
      </group>
    </group>
  )
}

/** Placeholder while loading: a spinning, glowing helix. */
function LoadingHelix({ light }: { light: boolean }) {
  const ref = useRef<THREE.Group>(null)
  const mat = useRef<THREE.MeshStandardMaterial>(null)
  const tube = useMemo(() => {
    const pts: THREE.Vector3[] = []
    for (let i = 0; i < 160; i++) {
      const t = i / 6
      pts.push(new THREE.Vector3(Math.cos(t) * 1.6, i * 0.05 - 4, Math.sin(t) * 1.6))
    }
    return new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 320, 0.16, 10, false)
  }, [])
  useFrame((s, dt) => {
    if (ref.current) ref.current.rotation.y += dt * 1.2
    if (mat.current) mat.current.emissiveIntensity = 0.6 + Math.sin(s.clock.elapsedTime * 3) * 0.3
  })
  return (
    <group ref={ref}>
      <mesh geometry={tube}>
        <meshStandardMaterial
          ref={mat}
          color={light ? '#c46e14' : '#00e5ff'}
          emissive={light ? '#7a3d00' : '#00b8d4'}
          emissiveIntensity={0.8}
          transparent
          opacity={light ? 0.85 : 0.6}
        />
      </mesh>
    </group>
  )
}

/* -------------------------------------------------------------- viewer */

const COLOR_MODES: Array<[ColorMode, string]> = [
  ['spectrum', 'Spectrum'],
  ['chain', 'Chain'],
  ['ss', 'Structure'],
  ['plddt', 'Confidence'],
]

function optionLabel(o: StructureOption) {
  return o.kind === 'alphafold' ? 'AlphaFold' : o.id
}

export function ProteinViewer({ gene, uniprot, label }: { gene: string; uniprot?: string; label: string }) {
  const [info, setInfo] = useState<ProteinInfo | null>(null)
  const [option, setOption] = useState<StructureOption | null>(null)
  const [structure, setStructure] = useState<Structure | null>(null)
  const [entryMeta, setEntryMeta] = useState<{ title?: string; method?: string; resolution?: number | null } | null>(null)
  const [phase, setPhase] = useState<string>('Resolving UniProt…')
  const [error, setError] = useState<string | null>(null)
  const [color, setColor] = useState<ColorMode>('spectrum')
  const [style, setStyle] = useState<Style>('cartoon')
  const [rotate, setRotate] = useState(true)
  const [playKey, setPlayKey] = useState(0)
  const light = useTheme() === 'light'

  // 1) resolve protein → structure options (UniProt, RCSB search, AlphaFold DB)
  useEffect(() => {
    let cancelled = false
    setInfo(null)
    setOption(null)
    setStructure(null)
    setError(null)
    setPhase('Resolving UniProt…')
    resolveProtein(gene, uniprot)
      .then((i) => {
        if (cancelled) return
        setInfo(i)
        const preferred = i.options.find((o) => o.kind === 'pdb') ?? i.options[0] ?? null
        setOption(preferred)
        if (!preferred) {
          setPhase('Trying BodyProt backend…')
          fetchViaBackend(gene)
            .then((text) => !cancelled && setStructure(buildStructure(text)))
            .catch(() => !cancelled && setError(`No PDB or AlphaFold structure found for ${gene}.`))
        }
      })
      .catch((e) => !cancelled && setError(e instanceof Error ? e.message : String(e)))
    return () => {
      cancelled = true
    }
  }, [gene, uniprot])

  // 2) download + parse the selected structure
  useEffect(() => {
    if (!option) return
    let cancelled = false
    setError(null)
    setStructure(null)
    setEntryMeta(null)
    setColor(option.kind === 'alphafold' ? 'plddt' : 'spectrum')
    setPhase(option.kind === 'alphafold' ? 'Downloading AlphaFold model…' : `Downloading ${option.id} from RCSB PDB…`)
    const key = `${option.kind}:${option.id}`
    const cached = textCache.get(key)
    const load = cached ? Promise.resolve(cached) : fetchStructureText(option)
    load
      .then((text) => {
        textCache.set(key, text)
        if (cancelled) return
        setPhase('Building model…')
        setStructure(buildStructure(text))
        setPlayKey((k) => k + 1)
      })
      .catch(async (e) => {
        if (cancelled) return
        try {
          const text = await fetchViaBackend(gene)
          if (!cancelled) setStructure(buildStructure(text))
        } catch {
          if (!cancelled) setError(e instanceof Error ? e.message : String(e))
        }
      })
    if (option.kind === 'pdb') pdbEntryInfo(option.id).then((m) => !cancelled && setEntryMeta(m))
    else setEntryMeta({ title: option.title, method: 'AlphaFold prediction', resolution: null })
    return () => {
      cancelled = true
    }
  }, [option, gene])

  const isAF = option?.kind === 'alphafold'
  const externalUrl = option
    ? option.kind === 'pdb'
      ? `https://www.rcsb.org/structure/${option.id}`
      : `https://alphafold.ebi.ac.uk/entry/${info?.accession}`
    : null

  return (
    <div className="viewer">
      <Canvas
        className="viewer-canvas"
        dpr={[1, 2]}
        camera={{ position: [0, 1.2, 19], fov: 35 }}
        gl={{ antialias: true, alpha: true }}
        onCreated={({ camera }) => {
          // keep the molecule centred in the area left of the side panel
          ;(camera as THREE.PerspectiveCamera).filmOffset = window.innerWidth > 900 ? 3.4 : 0
          ;(camera as THREE.PerspectiveCamera).updateProjectionMatrix()
        }}
      >
        {light ? (
          <>
            {/* white page: soft studio light, the ribbons carry the colour and inked edges carry the shape */}
            <fog attach="fog" args={['#ffffff', 30, 64]} />
            <hemisphereLight args={['#ffffff', '#e9e4dc', 1.1]} />
            <directionalLight position={[6, 10, 8]} intensity={1.9} />
            <directionalLight position={[-8, -2, -6]} intensity={0.7} color="#ffd9b0" />
            <Dust count={260} radius={30} size={0.06} color="#9aa4ae" blending={THREE.NormalBlending} />
            <HoloBase y={-TARGET_RADIUS - 1.4} radius={TARGET_RADIUS * 0.95} ink={bodyInk()} />
          </>
        ) : (
          <>
            <fog attach="fog" args={['#03060b', 26, 60]} />
            <ambientLight intensity={0.35} />
            <directionalLight position={[6, 10, 8]} intensity={1.6} />
            <directionalLight position={[-8, -4, -6]} intensity={0.6} color="#7c5cff" />
            <pointLight position={[0, -8, 6]} intensity={30} color="#00e5ff" distance={40} />
            <Dust count={500} radius={34} />
            <HoloBase y={-TARGET_RADIUS - 1.4} radius={TARGET_RADIUS * 0.95} />
          </>
        )}
        {structure ? (
          <Molecule structure={structure} color={color} style={style} playKey={playKey} />
        ) : (
          !error && <LoadingHelix light={light} />
        )}
        <OrbitControls
          enablePan={false}
          enableDamping
          dampingFactor={0.08}
          minDistance={8}
          maxDistance={40}
          autoRotate={rotate}
          autoRotateSpeed={0.7}
        />
        {!light && <Bloom strength={0.5} radius={0.55} threshold={0.15} />}
      </Canvas>

      <div className="hud hud-tl">
        <div className="eyebrow">Structure</div>
        <h2 className="hud-title">{label}</h2>
        <div className="hud-sub mono">
          {info?.gene ?? gene}
          {info?.accession ? ` · ${info.accession}` : ''}
          {info?.organism ? ` · ${info.organism}` : ''}
        </div>
        {info?.proteinName && <div className="hud-desc">{info.proteinName}</div>}
      </div>

      {info && info.options.length > 0 && (
        <div className="hud hud-tr">
          <div className="eyebrow">Source</div>
          <div className="chips">
            {info.options.slice(0, 9).map((o) => (
              <button
                key={`${o.kind}:${o.id}`}
                className={`chip ${option && o.kind === option.kind && o.id === option.id ? 'on' : ''} ${o.kind === 'alphafold' ? 'af' : ''}`}
                onClick={() => setOption(o)}
              >
                {optionLabel(o)}
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="hud hud-bl">
        {!structure && !error && (
          <div className="loading-line">
            <span className="pulse-dot" />
            {phase}
          </div>
        )}
        {error && <div className="hud-error">{error}</div>}
        {structure && (
          <>
            {entryMeta?.title && <div className="hud-desc clamp">{entryMeta.title}</div>}
            <div className="stats mono">
              <span>{entryMeta?.method ?? (isAF ? 'AlphaFold' : 'Experimental')}</span>
              {entryMeta?.resolution ? <span>{entryMeta.resolution.toFixed(2)} Å</span> : null}
              {option?.kind === 'alphafold' && option.plddt ? <span>pLDDT {option.plddt.toFixed(1)}</span> : null}
              <span>
                {structure.chains.length} chain{structure.chains.length === 1 ? '' : 's'}
              </span>
              <span>{structure.residueCount.toLocaleString()} res</span>
              {structure.ligands.length ? <span>{structure.ligands.length} ligands</span> : null}
            </div>
            {color === 'plddt' && (
              <div className="legend">
                <i style={{ background: '#0053d6' }} />
                &gt;90
                <i style={{ background: '#65cbf3' }} />
                70–90
                <i style={{ background: '#ffdb13' }} />
                50–70
                <i style={{ background: '#ff7d45' }} />
                &lt;50
              </div>
            )}
          </>
        )}
      </div>

      <div className="hud hud-br">
        <div className="seg">
          {COLOR_MODES.filter(([m]) => m !== 'plddt' || isAF).map(([m, l]) => (
            <button key={m} className={color === m ? 'on' : ''} onClick={() => setColor(m)}>
              {l}
            </button>
          ))}
        </div>
        <div className="seg">
          <button className={style === 'cartoon' ? 'on' : ''} onClick={() => setStyle('cartoon')}>
            Ribbon
          </button>
          <button className={style === 'atoms' ? 'on' : ''} onClick={() => setStyle('atoms')}>
            + Atoms
          </button>
        </div>
        <div className="seg">
          <button className={rotate ? 'on' : ''} onClick={() => setRotate((r) => !r)} title="Auto-rotate">
            ⟳
          </button>
          <button onClick={() => setPlayKey((k) => k + 1)} title="Replay build animation">
            ▶
          </button>
          {externalUrl && (
            <a href={externalUrl} target="_blank" rel="noreferrer" title="Open the source entry">
              ↗
            </a>
          )}
        </div>
      </div>
    </div>
  )
}
