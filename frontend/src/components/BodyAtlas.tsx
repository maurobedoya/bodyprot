import { Canvas, useFrame, useThree, type ThreeEvent } from '@react-three/fiber'
import { Html, OrbitControls, useGLTF } from '@react-three/drei'
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import * as THREE from 'three'
import type { OrbitControls as OrbitControlsImpl } from 'three-stdlib'
import { makeHoloMaterial } from '../lib/holo'
import { ORGANS, meshOf, organLabel, type Body, type OrganDef, type Sex, type Species } from '../lib/organs'
import { Dust, HoloBase } from './fx'
import { bodyInk, useTheme } from '../lib/theme'
import { fitFemaleGeometry, fitFemalePoint, makeHair, makeHairBacking, makeHairMaterial } from '../lib/bodyShape'

export type Heatmap = Record<string, { count: number; proteins: string[] }>

const MODEL_URL: Record<Body, string> = { female: '/models/body_female.glb', male: '/models/body_male.glb', mouse: '/models/body_mouse.glb' }
// outer body: the female uses Blender Studio's realistic base mesh (CC0); the male keeps the HRA skin
const SKIN_URL: Record<Body, string> = { female: '/models/body_female_skin.glb', male: '/models/body_male.glb', mouse: '/models/body_mouse.glb' }
const S = 4 // metres → scene units
const HOME_TARGET = new THREE.Vector3(0, 3.5, 0)
const HOME_DIST = 16
const HOME_DIST_BOTH = 19.5
// the mouse lies on the platform: 1.42 m nose to tail base (16x life size), 0.31 m high
const MOUSE_TARGET = new THREE.Vector3(-1.1, 1.4, 0)
const MOUSE_DIST = 20
/** x offset (metres) of each body when both are shown side by side */
const SIDE_X: Record<Body, number> = { female: -0.62, male: 0.62, mouse: 0 }

export type BodyMode = 'both' | Sex

/** Marker points for an organ in one body (the female body is gently reshaped, see lib/bodyShape). */
function markersOf(o: OrganDef, sex: Body): [number, number, number][] {
  const pts = o.markers?.[sex] ?? []
  return sex === 'female' ? pts.map((p) => fitFemalePoint(p)) : pts.map((p) => [p[0], p[1], p[2]])
}
type Bounds = Record<string, THREE.Box3>

/**
 * Which body the camera focuses for an organ: its own body if sex-specific, else the body the user
 * clicked it on (male when no body was clicked, e.g. picked from the side panel).
 */
function bodyFor(o: OrganDef, mode: BodyMode, focusSex: Body | null, species: Species): Body {
  if (species === 'mouse') return 'mouse'
  if (mode !== 'both') return mode
  return o.sex ?? (focusSex === 'mouse' ? null : focusSex) ?? 'male'
}

const COLD = new THREE.Color('#e0a458')
const HOT = new THREE.Color('#ff6a1f')
const IDLE = new THREE.Color('#6b7a88')
/** hologram line colour on the dark theme */
const HOLO = '#b9d3e3'

function heat(count: number, max: number) {
  if (!count) return IDLE.clone()
  const t = Math.min(1, count / Math.max(1, max))
  return COLD.clone().lerp(HOT, t)
}

/* ---------------------------------------------------------- skin shell */

function useSkinMaterial() {
  return useMemo(
    () =>
      new THREE.ShaderMaterial({
        uniforms: { uScan: { value: 0 }, uColor: { value: new THREE.Color('#38e8ff') }, uOpacity: { value: 1 }, uLight: { value: 0 } },
        vertexShader: /* glsl */ `
          varying vec3 vN; varying vec3 vV; varying vec3 vW;
          void main() {
            vN = normalize(normalMatrix * normal);
            vec4 mv = modelViewMatrix * vec4(position, 1.0);
            vV = -mv.xyz;
            vW = (modelMatrix * vec4(position, 1.0)).xyz;
            gl_Position = projectionMatrix * mv;
          }`,
        fragmentShader: /* glsl */ `
          uniform float uScan; uniform vec3 uColor; uniform float uOpacity; uniform float uLight;
          varying vec3 vN; varying vec3 vV; varying vec3 vW;
          void main() {
            float f = pow(1.0 - abs(dot(normalize(vN), normalize(vV))), 2.4);
            float lines = smoothstep(0.9, 1.0, 0.5 + 0.5 * sin(vW.y * 110.0)) * 0.13;
            float band = smoothstep(0.35, 0.0, abs(vW.y - uScan));
            vec3 col = uColor * (f * 1.6 + lines * 1.4 + 0.035) + vec3(0.9, 0.95, 1.0) * band * 0.35;
            float a = clamp(f * 0.8 + lines * 0.5 + band * 0.18 + 0.025, 0.0, 1.0) * uOpacity;
            // on a white page the lines are drawn as ink instead of light
            gl_FragColor = uLight > 0.5 ? vec4(uColor, clamp(f * 1.25 + lines * 0.9 + band * 0.1 + 0.035, 0.0, 1.0) * min(uOpacity, 1.0)) : vec4(col, a);
          }`,
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
        side: THREE.FrontSide,
      }),
    [],
  )
}

/* -------------------------------------------------------------- organs */

type OrganState = { def: OrganDef; count: number }

function OrganMesh({
  geometry,
  state,
  max,
  selected,
  hovered,
  dimmed,
  onSelect,
  onHover,
}: {
  geometry: THREE.BufferGeometry
  state: OrganState
  max: number
  selected: boolean
  hovered: boolean
  dimmed: boolean
  onSelect: (id: string) => void
  onHover: (id: string | null) => void
}) {
  const holo = useMemo(() => makeHoloMaterial({ vertexColors: false }), [])
  const light = useTheme() === 'light'
  const phase = useMemo(() => Math.random() * Math.PI * 2, [])
  const target = useMemo(() => heat(state.count, max), [state.count, max])
  useEffect(() => {
    const m = holo.material
    m.transparent = true
    m.depthWrite = true
    // some HRA organ surfaces (e.g. the female right upper lung lobe) have faces wound
    // inward; drawing both sides keeps them from vanishing as holes
    m.side = THREE.DoubleSide
    m.roughness = 0.4
    holo.uniforms.uScanAmt.value = 0.22
  }, [holo])
  useFrame((s, dt) => {
    const m = holo.material
    m.color.lerp(target, 1 - Math.exp(-dt * 6))
    const lit = state.count > 0
    const idle = light ? 0.1 : 0.16
    const goalOpacity = selected ? 0.95 : hovered ? 0.85 : dimmed ? (lit ? 0.22 : idle * 0.4) : lit ? 0.78 : idle
    m.opacity += (goalOpacity - m.opacity) * (1 - Math.exp(-dt * 6))
    const pulse = lit ? 0.45 + 0.4 * (0.5 + 0.5 * Math.sin(s.clock.elapsedTime * 2.2 + phase)) : 0.2
    holo.uniforms.uRim.value = selected ? 1.4 : hovered ? 1.1 : dimmed ? 0.15 : pulse
    holo.uniforms.uScanY.value = (s.clock.elapsedTime * 1.4) % 9 - 1
  })
  return (
    <mesh
      geometry={geometry}
      material={holo.material}
      onClick={(e: ThreeEvent<MouseEvent>) => {
        e.stopPropagation()
        onSelect(state.def.id)
      }}
      onPointerOver={(e) => {
        e.stopPropagation()
        onHover(state.def.id)
      }}
      onPointerOut={() => onHover(null)}
    />
  )
}

function Markers({
  state,
  sex,
  max,
  selected,
  onSelect,
  onHover,
}: {
  state: OrganState
  sex: Body
  max: number
  selected: boolean
  onSelect: (id: string) => void
  onHover: (id: string | null) => void
}) {
  const ref = useRef<THREE.Group>(null)
  const color = useMemo(() => (state.count ? heat(state.count, max) : new THREE.Color('#5f7a92')), [state.count, max])
  useFrame((s) => {
    ref.current?.children.forEach((c, i) => {
      const k = 1 + 0.25 * Math.sin(s.clock.elapsedTime * 3 + i)
      c.scale.setScalar(selected ? 1.5 * k : k)
    })
  })
  return (
    <group ref={ref}>
      {markersOf(state.def, sex).map((p, i) => (
        <mesh
          key={i}
          position={[p[0], p[1], p[2]]}
          onClick={(e) => {
            e.stopPropagation()
            onSelect(state.def.id)
          }}
          onPointerOver={(e) => {
            e.stopPropagation()
            onHover(state.def.id)
          }}
          onPointerOut={() => onHover(null)}
        >
          <sphereGeometry args={[0.0055, 16, 12]} />
          <meshBasicMaterial color={color} transparent opacity={state.count || selected ? 0.95 : 0.22} depthWrite={false} toneMapped={false} />
        </mesh>
      ))}
    </group>
  )
}

/* ------------------------------------------------------------- camera */

function CameraRig({
  focus,
  controls,
  homeTarget,
  homeDist,
}: {
  focus: { center: THREE.Vector3; dist: number } | null
  controls: React.RefObject<OrbitControlsImpl | null>
  homeTarget: THREE.Vector3
  homeDist: number
}) {
  const { camera } = useThree()
  const anim = useRef<{ t: number; fromT: THREE.Vector3; toT: THREE.Vector3; fromD: number; toD: number } | null>(null)
  useEffect(() => {
    const c = controls.current
    if (!c) return
    const toT = focus ? focus.center.clone() : homeTarget.clone()
    const toD = focus ? focus.dist : homeDist
    anim.current = { t: 0, fromT: c.target.clone(), toT, fromD: camera.position.distanceTo(c.target), toD }
  }, [focus, camera, controls, homeTarget, homeDist])
  useFrame((_, dt) => {
    const a = anim.current
    const c = controls.current
    if (!a || !c) return
    a.t = Math.min(1, a.t + dt / 1.3)
    const k = a.t < 0.5 ? 4 * a.t * a.t * a.t : 1 - Math.pow(-2 * a.t + 2, 3) / 2
    const dir = camera.position.clone().sub(c.target).normalize()
    c.target.lerpVectors(a.fromT, a.toT, k)
    const d = THREE.MathUtils.lerp(a.fromD, a.toD, k)
    camera.position.copy(c.target).addScaledVector(dir, d)
    c.update()
    if (a.t >= 1) anim.current = null
  })
  return null
}

/* -------------------------------------------------------------- scene */

function BodyModel({
  sex,
  offsetX,
  states,
  max,
  selected,
  hovered,
  showSkin,
  onSelect,
  onHover,
  onBounds,
}: {
  sex: Body
  offsetX: number
  states: Record<string, OrganState>
  max: number
  selected: string | null
  hovered: string | null
  showSkin: boolean
  onSelect: (id: string) => void
  onHover: (id: string | null) => void
  onBounds: (sex: Body, b: Bounds) => void
}) {
  const gltf = useGLTF(MODEL_URL[sex], false, true)
  const skinGltf = useGLTF(SKIN_URL[sex], false, true)
  const skinMat = useSkinMaterial()
  const light = useTheme() === 'light'
  const meshes = useMemo(() => {
    // The GLB is meshopt-quantised: positions/normals are normalised ints with a
    // dequantising node transform. Bake everything into plain float geometry.
    const out: Record<string, THREE.BufferGeometry> = {}
    gltf.scene.updateMatrixWorld(true)
    gltf.scene.traverse((o) => {
      if (sex === 'female' && o.name === 'body') return
      const m = o as THREE.Mesh
      if (!m.isMesh) return
      const src = m.geometry
      const g = new THREE.BufferGeometry()
      const toFloat = (a: THREE.BufferAttribute | THREE.InterleavedBufferAttribute) => {
        const arr = new Float32Array(a.count * 3)
        for (let i = 0; i < a.count; i++) arr.set([a.getX(i), a.getY(i), a.getZ(i)], i * 3)
        return new THREE.BufferAttribute(arr, 3)
      }
      g.setAttribute('position', toFloat(src.attributes.position))
      if (src.attributes.normal) g.setAttribute('normal', toFloat(src.attributes.normal))
      if (src.index) g.setIndex(src.index)
      g.applyMatrix4(m.matrixWorld)
      if (sex === 'female') fitFemaleGeometry(g)
      if (sex === 'female' || !src.attributes.normal) g.computeVertexNormals()
      g.computeBoundingBox()
      out[o.name || m.parent?.name || ''] = g
    })
    if (sex === 'female') {
      skinGltf.scene.updateMatrixWorld(true)
      skinGltf.scene.traverse((o) => {
        const m = o as THREE.Mesh
        if (!m.isMesh || out.body) return
        const src = m.geometry.attributes.position
        const g = new THREE.BufferGeometry()
        const arr = new Float32Array(src.count * 3)
        for (let i = 0; i < src.count; i++) arr.set([src.getX(i), src.getY(i), src.getZ(i)], i * 3)
        g.setAttribute('position', new THREE.BufferAttribute(arr, 3))
        if (m.geometry.index) g.setIndex(m.geometry.index)
        g.applyMatrix4(m.matrixWorld)
        g.computeVertexNormals()
        g.computeBoundingBox()
        out.body = g
      })
    }
    return out
  }, [gltf, skinGltf, sex])

  useEffect(() => {
    const b: Bounds = {}
    const shift = new THREE.Vector3(offsetX, 0, 0)
    for (const o of ORGANS) {
      const mk = markersOf(o, sex)
      if (meshes[meshOf(o)]) b[o.id] = meshes[meshOf(o)].boundingBox!.clone()
      else if (mk.length) b[o.id] = new THREE.Box3().setFromPoints(mk.map((p) => new THREE.Vector3(...p))).expandByScalar(0.04)
      else continue
      b[o.id].translate(shift)
      b[o.id].min.multiplyScalar(S)
      b[o.id].max.multiplyScalar(S)
    }
    onBounds(sex, b)
  }, [meshes, onBounds, sex, offsetX])

  const hair = useMemo(() => {
    if (sex !== 'female') return null
    const mat = makeHairMaterial()
    const back = makeHairBacking()
    return { geo: makeHair(), mat, back, mats: [mat, back] }
  }, [sex])
  useEffect(
    () => () => {
      if (!hair) return
      hair.geo.dispose()
      hair.mats.forEach((m) => m.dispose())
    },
    [hair],
  )

  useEffect(() => {
    const ink = light ? bodyInk() : HOLO
    for (const m of [skinMat, hair?.mat, hair?.back]) {
      if (!m) continue
      m.uniforms.uLight.value = light ? 1 : 0
      m.uniforms.uColor?.value.set(ink)
      if (m !== hair?.back) m.blending = light ? THREE.NormalBlending : THREE.AdditiveBlending
      m.needsUpdate = true
    }
  }, [light, skinMat, hair])

  useFrame((s) => {
    skinMat.uniforms.uScan.value = ((s.clock.elapsedTime * 0.35) % 1) * 1.9 - 0.1
    const goal = showSkin ? (selected === 'skin' ? 1.6 : 1) : 0.12
    skinMat.uniforms.uOpacity.value += (goal - skinMat.uniforms.uOpacity.value) * 0.08
    if (hair) {
      const o = Math.min(1, skinMat.uniforms.uOpacity.value)
      hair.mat.uniforms.uOpacity.value = o
      // the dark backing hides the brain under the hair, except when the brain is being looked at
      const b = hair.back.uniforms.uOpacity
      b.value += ((selected === 'brain' || hovered === 'brain' ? 0 : o) - b.value) * 0.1
    }
  })


  return (
    <group scale={S} position={[offsetX * S, 0, 0]}>
      {ORGANS.filter((o) => meshOf(o) !== 'body' && meshes[meshOf(o)]).map((o) => (
        <OrganMesh
          key={o.id}
          geometry={meshes[meshOf(o)]}
          state={states[o.id]}
          max={max}
          selected={selected === o.id}
          hovered={hovered === o.id}
          dimmed={!!selected && selected !== o.id && selected !== 'skin'}
          onSelect={onSelect}
          onHover={onHover}
        />
      ))}
      {ORGANS.filter((o) => o.markers?.[sex] && !meshes[meshOf(o)]).map((o) => (
        <Markers key={o.id} state={states[o.id]} sex={sex} max={max} selected={selected === o.id} onSelect={onSelect} onHover={onHover} />
      ))}
      {meshes.body && <mesh geometry={meshes.body} material={skinMat} renderOrder={10} raycast={() => null} />}
      {hair && (
        <>
          <mesh geometry={hair.geo} material={hair.back} renderOrder={10.5} raycast={() => null} />
          <mesh geometry={hair.geo} material={hair.mat} renderOrder={11} raycast={() => null} />
        </>
      )}
    </group>
  )
}

function Labels({
  states,
  bounds,
  sexes,
  mode,
  focusSex,
  selected,
  hovered,
  onPick,
  onHover,
}: {
  states: Record<string, OrganState>
  bounds: Partial<Record<Body, Bounds>>
  sexes: Body[]
  mode: BodyMode
  focusSex: Body | null
  selected: string | null
  hovered: string | null
  onPick: (sex: Body, id: string) => void
  onHover: (id: string | null) => void
}) {
  // every body gets its own labels (findings are not sex-specific, so shared organs show on both)
  return (
    <>
      {sexes.flatMap((sex) =>
        ORGANS.filter(
          (o) =>
            bounds[sex]?.[o.id] &&
            (states[o.id].count > 0 || o.id === selected || o.id === hovered) &&
            (o.id !== 'skin' || sex === sexes[sexes.length - 1]),
        ).map((o) => {
          const b = bounds[sex]![o.id]
          const c = b.getCenter(new THREE.Vector3())
          // in the two-body view labels go outward (female ← left, male → right)
          const side = mode === 'both' ? (sex === 'female' ? -1 : 1) : c.x >= 0 ? 1 : -1
          const pos: [number, number, number] = [o.id === 'skin' ? 1.4 : side * (Math.abs(b.max.x - c.x) + 0.35) + c.x, c.y, c.z]
          const focused = !o.sex && mode === 'both' ? sex === (focusSex ?? 'male') : true
          const on = (o.id === selected && focused) || o.id === hovered
          return (
            <Html key={`${sex}-${o.id}`} position={pos} center zIndexRange={[10, 0]} style={{ pointerEvents: 'none' }}>
              <div
                className={`organ-tag clickable ${on ? 'on' : ''} ${side < 0 ? 'left' : ''}`}
                role="button"
                title={`Show ${o.label}`}
                onClick={(e) => {
                  e.stopPropagation()
                  onPick(sex, o.id)
                }}
                onPointerEnter={() => onHover(o.id)}
                onPointerLeave={() => onHover(null)}
              >
                <span className="dot" />
                {o.label}
                {states[o.id].count ? <b>{states[o.id].count}</b> : null}
              </div>
            </Html>
          )
        }),
      )}
    </>
  )
}

export function BodyAtlas({
  heatmap,
  selected,
  onSelect,
  compact = false,
  species = 'human',
  onSpecies,
}: {
  heatmap: Heatmap
  selected: string | null
  onSelect: (id: string | null) => void
  compact?: boolean
  species?: Species
  /** offers the human / mouse switch when given */
  onSpecies?: (s: Species) => void
}) {
  const controls = useRef<OrbitControlsImpl | null>(null)
  const light = useTheme() === 'light'
  const [hovered, setHovered] = useState<string | null>(null)
  const [mode, setMode] = useState<BodyMode>('both')
  // the body the user last clicked an organ on, so a shared organ is focused on that body
  const [focusSex, setFocusSex] = useState<Body | null>(null)
  const pick = useCallback(
    (sex: Body, id: string) => {
      setFocusSex(sex)
      onSelect(id)
    },
    [onSelect],
  )
  const [bounds, setBoundsState] = useState<Partial<Record<Body, Bounds>>>({})
  const setBounds = useCallback((sex: Body, b: Bounds) => setBoundsState((prev) => ({ ...prev, [sex]: b })), [])
  const mouse = species === 'mouse'
  const sexes: Body[] = mouse ? ['mouse'] : mode === 'both' ? ['female', 'male'] : [mode]
  const xOf = (sex: Body) => (!mouse && mode === 'both' ? SIDE_X[sex] : 0)
  const [showSkin, setShowSkin] = useState(true)
  const [rotate, setRotate] = useState(true)

  const states = useMemo(() => {
    const out: Record<string, OrganState> = {}
    for (const o of ORGANS) out[o.id] = { def: o, count: heatmap[o.id]?.count ?? 0 }
    return out
  }, [heatmap])
  const max = useMemo(() => Math.max(1, ...Object.values(heatmap).map((h) => h.count)), [heatmap])

  const focus = useMemo(() => {
    if (!selected || selected === 'skin') return null
    const def = ORGANS.find((o) => o.id === selected)
    const b = def && bounds[bodyFor(def, mode, focusSex, species)]?.[selected]
    if (!b) return null
    const size = b.getSize(new THREE.Vector3()).length()
    return { center: b.getCenter(new THREE.Vector3()), dist: Math.max(2.6, size * 3.2) }
  }, [selected, bounds, mode, focusSex, species])

  useEffect(() => {
    document.body.style.cursor = hovered ? 'pointer' : ''
    return () => {
      document.body.style.cursor = ''
    }
  }, [hovered])

  return (
    <div className={`atlas ${compact ? 'compact' : ''}`}>
      <Canvas
        dpr={[1, 2]}
        camera={{ position: [6.2, 4.6, 14.7], fov: 32 }}
        onCreated={({ camera }) => {
          // shift the image left so the body sits beside the side panel
          ;(camera as THREE.PerspectiveCamera).filmOffset = compact || window.innerWidth <= 900 ? 0 : 3.2
          ;(camera as THREE.PerspectiveCamera).updateProjectionMatrix()
        }}
        gl={{ antialias: true, alpha: true }}
        onPointerMissed={() => onSelect(null)}
      >
        <fog attach="fog" args={[light ? '#ffffff' : '#03060b', 18, 40]} />
        <ambientLight intensity={0.4} />
        <directionalLight position={[4, 9, 6]} intensity={1.6} />
        <directionalLight position={[-6, 2, -6]} intensity={0.7} color="#9fb4c4" />
        <pointLight position={[0, 1, 4]} intensity={14} color="#ffd2a0" distance={18} />
        {!light && <Dust count={260} radius={22} size={0.05} color="#c9d6df" />}
        {sexes.map((sex) => (
          <group key={sex} position={[xOf(sex) * S, 0, 0]}>
            <HoloBase y={0} radius={mouse ? 3.4 : mode === 'both' ? 1.5 : 1.9} ink={light ? bodyInk() : undefined} color="#8fa9ba" />
            {!mouse && mode === 'both' && (
              <Html position={[0, -0.25, 1.2]} center zIndexRange={[10, 0]} style={{ pointerEvents: 'none' }}>
                <div className={`sex-tag ${sex}`}>{sex === 'female' ? '♀ Female' : '♂ Male'}</div>
              </Html>
            )}
          </group>
        ))}
        <Suspense fallback={<Html center className="atlas-loading">Loading anatomy…</Html>}>
          {sexes.map((sex) => (
            <BodyModel
              key={sex}
              sex={sex}
              offsetX={xOf(sex)}
              states={states}
              max={max}
              selected={selected}
              hovered={hovered}
              showSkin={showSkin}
              onSelect={(id) => pick(sex, id)}
              onHover={setHovered}
              onBounds={setBounds}
            />
          ))}
          <Labels
            states={states}
            bounds={bounds}
            sexes={sexes}
            mode={mouse ? 'male' : mode}
            focusSex={focusSex}
            selected={selected}
            hovered={hovered}
            onPick={pick}
            onHover={setHovered}
          />
        </Suspense>
        <CameraRig
          focus={focus}
          controls={controls}
          homeTarget={mouse ? MOUSE_TARGET : HOME_TARGET}
          homeDist={mouse ? MOUSE_DIST : mode === 'both' ? HOME_DIST_BOTH : HOME_DIST}
        />
        <OrbitControls
          ref={controls}
          target={HOME_TARGET.toArray() as [number, number, number]}
          enablePan={false}
          enableDamping
          dampingFactor={0.08}
          minDistance={1.6}
          maxDistance={24}
          autoRotate={rotate && !selected}
          autoRotateSpeed={0.45}
        />
        
      </Canvas>

      <div className="atlas-tools">
        {onSpecies && (
          <div className="seg" role="group" aria-label="Species">
            <button className={!mouse ? 'on' : ''} onClick={() => onSpecies('human')} title="Human bodies (human and unspecified findings)">
              Human
            </button>
            <button className={mouse ? 'on' : ''} onClick={() => onSpecies('mouse')} title="Mouse (findings from mouse work)">
              Mouse
            </button>
          </div>
        )}
        {!mouse && (
          <>
        <button className={mode === 'both' ? 'on' : ''} onClick={() => setMode('both')} title="Show female and male bodies">
          ♀♂
        </button>
        <button className={mode === 'female' ? 'on' : ''} onClick={() => setMode('female')} title="Female body only">
          ♀
        </button>
        <button className={mode === 'male' ? 'on' : ''} onClick={() => setMode('male')} title="Male body only">
          ♂
        </button>
          </>
        )}
        <button className={showSkin ? 'on' : ''} onClick={() => setShowSkin((s) => !s)} title="Toggle body surface">
          Skin
        </button>
        <button className={rotate ? 'on' : ''} onClick={() => setRotate((r) => !r)} title="Auto-rotate">
          ⟳
        </button>
        <button onClick={() => onSelect(null)} title="Reset view">
          ⌂
        </button>
      </div>
      {hovered && hovered !== selected && <div className="atlas-hover mono">{organLabel(hovered)}</div>}
    </div>
  )
}

useGLTF.preload(MODEL_URL.female, false, true)
useGLTF.preload(SKIN_URL.female, false, true)
useGLTF.preload(MODEL_URL.male, false, true)
useGLTF.preload(MODEL_URL.mouse, false, true)
