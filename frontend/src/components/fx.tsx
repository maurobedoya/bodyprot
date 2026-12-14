import { useFrame, extend, type ThreeElement } from '@react-three/fiber'
import { Effects } from '@react-three/drei'
import { useMemo, useRef } from 'react'
import * as THREE from 'three'
import { UnrealBloomPass } from 'three-stdlib'
import { glowSprite } from '../lib/holo'

extend({ UnrealBloomPass })
declare module '@react-three/fiber' {
  interface ThreeElements {
    unrealBloomPass: ThreeElement<typeof UnrealBloomPass>
  }
}

/** Soft bloom so emissive edges glow. */
export function Bloom({ strength = 0.55, radius = 0.5, threshold = 0.2 }) {
  return (
    <Effects disableGamma>
      <unrealBloomPass args={[new THREE.Vector2(256, 256), strength, radius, threshold]} />
    </Effects>
  )
}

/** Slowly drifting dust field. */
export function Dust({
  count = 600,
  radius = 40,
  color = '#7fe9ff',
  size = 0.12,
  blending = THREE.AdditiveBlending as THREE.Blending,
}) {
  const ref = useRef<THREE.Points>(null)
  const geom = useMemo(() => {
    const arr = new Float32Array(count * 3)
    for (let i = 0; i < count; i++) {
      const r = radius * Math.cbrt(Math.random())
      const th = Math.random() * Math.PI * 2
      const ph = Math.acos(2 * Math.random() - 1)
      arr[i * 3] = r * Math.sin(ph) * Math.cos(th)
      arr[i * 3 + 1] = r * Math.cos(ph)
      arr[i * 3 + 2] = r * Math.sin(ph) * Math.sin(th)
    }
    const g = new THREE.BufferGeometry()
    g.setAttribute('position', new THREE.BufferAttribute(arr, 3))
    return g
  }, [count, radius])
  useFrame((_, dt) => {
    if (ref.current) ref.current.rotation.y += dt * 0.01
  })
  return (
    <points ref={ref} geometry={geom}>
      <pointsMaterial
        size={size}
        map={glowSprite()}
        color={color}
        transparent
        opacity={0.5}
        depthWrite={false}
        blending={blending}
        sizeAttenuation
      />
    </points>
  )
}

/** Holographic base: concentric rings + tick marks, gently rotating. */
export function HoloBase({ y = 0, radius = 6, color = '#5cf0ff', ink }: { y?: number; radius?: number; color?: string; ink?: string }) {
  if (ink) color = ink
  const blend = ink ? THREE.NormalBlending : THREE.AdditiveBlending
  const k0 = ink ? 0.55 : 1
  const g = useRef<THREE.Group>(null)
  useFrame((_, dt) => {
    if (g.current) g.current.rotation.y -= dt * 0.08
  })
  const ticks = useMemo(() => {
    const pts: number[] = []
    for (let i = 0; i < 120; i++) {
      const a = (i / 120) * Math.PI * 2
      const r0 = radius * 1.08
      const r1 = radius * (i % 10 === 0 ? 1.18 : 1.12)
      pts.push(Math.cos(a) * r0, 0, Math.sin(a) * r0, Math.cos(a) * r1, 0, Math.sin(a) * r1)
    }
    const geo = new THREE.BufferGeometry()
    geo.setAttribute('position', new THREE.Float32BufferAttribute(pts, 3))
    return geo
  }, [radius])
  return (
    <group ref={g} position={[0, y, 0]}>
      {[1, 0.72, 0.4].map((k, i) => (
        <mesh key={i} rotation={[-Math.PI / 2, 0, 0]}>
          <ringGeometry args={[radius * k - 0.02, radius * k, 128]} />
          <meshBasicMaterial color={color} transparent opacity={(0.35 - i * 0.08) * k0} depthWrite={false} blending={blend} />
        </mesh>
      ))}
      <lineSegments geometry={ticks}>
        <lineBasicMaterial color={color} transparent opacity={0.35 * k0} depthWrite={false} blending={blend} />
      </lineSegments>
      <mesh rotation={[-Math.PI / 2, 0, 0]}>
        <circleGeometry args={[radius * 1.2, 96]} />
        <meshBasicMaterial color={color} transparent opacity={0.035} depthWrite={false} blending={blend} />
      </mesh>
    </group>
  )
}
