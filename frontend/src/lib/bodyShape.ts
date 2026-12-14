import * as THREE from 'three'

/**
 * Female figure: the outer body is Blender Studio's "Human Base Meshes" realistic female (CC0),
 * scaled to the HRA donor's height (1.666 m), feet at y = 0, face toward +z
 * (public/models/body_female_skin.glb). The HRA v1.5 organs come from a heavier donor, so they are
 * fitted into her: each horizontal slice is scaled in x and z about the torso's centre line, with
 * ratios measured by slicing both bodies (torso half-width and front-to-back depth).
 * Rows: [y, x scale, z scale, HRA torso mid z, new torso mid z]; smoothed; clamped at both ends.
 */
const FIT: [number, number, number, number, number][] = [
  [0.68, 0.839, 0.823, -0.011, -0.041],
  [0.7, 0.846, 0.821, -0.016, -0.041],
  [0.72, 0.856, 0.825, -0.022, -0.042],
  [0.74, 0.866, 0.836, -0.028, -0.045],
  [0.76, 0.876, 0.85, -0.034, -0.049],
  [0.78, 0.885, 0.863, -0.038, -0.054],
  [0.8, 0.89, 0.874, -0.039, -0.058],
  [0.82, 0.893, 0.875, -0.038, -0.061],
  [0.84, 0.895, 0.868, -0.034, -0.062],
  [0.86, 0.899, 0.86, -0.028, -0.06],
  [0.88, 0.902, 0.85, -0.02, -0.056],
  [0.9, 0.905, 0.839, -0.012, -0.05],
  [0.92, 0.906, 0.828, -0.004, -0.043],
  [0.94, 0.906, 0.806, 0.002, -0.035],
  [0.96, 0.901, 0.774, 0.006, -0.026],
  [0.98, 0.893, 0.737, 0.009, -0.019],
  [1, 0.879, 0.702, 0.01, -0.013],
  [1.02, 0.861, 0.672, 0.01, -0.009],
  [1.04, 0.844, 0.657, 0.009, -0.006],
  [1.06, 0.832, 0.662, 0.006, -0.006],
  [1.08, 0.821, 0.675, 0.002, -0.006],
  [1.1, 0.818, 0.69, -0.001, -0.007],
  [1.12, 0.82, 0.708, -0.004, -0.008],
  [1.14, 0.837, 0.724, -0.006, -0.009],
  [1.16, 0.855, 0.733, -0.008, -0.01],
  [1.18, 0.872, 0.748, -0.009, -0.011],
  [1.2, 0.889, 0.759, -0.011, -0.013],
  [1.22, 0.905, 0.769, -0.015, -0.017],
  [1.24, 0.906, 0.77, -0.019, -0.023],
  [1.26, 0.907, 0.77, -0.024, -0.029],
  [1.28, 0.908, 0.763, -0.029, -0.036],
  [1.3, 0.908, 0.757, -0.034, -0.043],
  [1.32, 0.909, 0.751, -0.039, -0.048],
  [1.34, 0.901, 0.751, -0.042, -0.051],
  [1.36, 0.875, 0.75, -0.043, -0.051],
  [1.38, 0.85, 0.75, -0.038, -0.048],
  [1.4, 0.825, 0.774, -0.028, -0.036],
  [1.42, 0.825, 0.8, -0.016, -0.024],
  [1.44, 0.841, 0.836, -0.003, -0.011],
  [1.46, 0.885, 0.875, 0.008, 0],
  [1.48, 0.928, 0.926, 0.015, 0.009],
  [1.5, 0.973, 0.952, 0.017, 0.009],
  [1.52, 0.993, 0.976, 0.015, 0.007],
  [1.54, 1.004, 0.983, 0.012, 0.003],
  [1.56, 1.006, 0.986, 0.008, 0],
  [1.58, 1.007, 0.978, 0.004, -0.004],
  [1.6, 1.009, 0.97, 0.002, -0.007],
  [1.62, 1.007, 0.962, 0, -0.008],
  [1.64, 1.007, 0.962, 0, -0.008],
  [1.66, 1.007, 0.962, -0.001, -0.008],
]

export function fitFemalePoint(p: readonly [number, number, number]): [number, number, number] {
  const [x, y, z] = p
  let a = FIT[0]
  let b = FIT[0]
  let t = 0
  if (y >= FIT[FIT.length - 1][0]) a = b = FIT[FIT.length - 1]
  else if (y > FIT[0][0]) {
    const i = Math.min(FIT.length - 1, Math.floor((y - FIT[0][0]) / 0.02) + 1)
    a = FIT[i - 1]
    b = FIT[i]
    t = (y - a[0]) / (b[0] - a[0])
  }
  const l = (k: number) => a[k] + (b[k] - a[k]) * t
  return [x * l(1), y, l(4) + (z - l(3)) * l(2)]
}

export function fitFemaleGeometry(geo: THREE.BufferGeometry) {
  const pos = geo.attributes.position as THREE.BufferAttribute
  for (let i = 0; i < pos.count; i++) {
    const [x, y, z] = fitFemalePoint([pos.getX(i), pos.getY(i), pos.getZ(i)])
    pos.setXYZ(i, x, y, z)
  }
  pos.needsUpdate = true
}

/** smoothstep that also accepts e0 > e1 (then it falls from 1 to 0) */
const smooth = (e0: number, e1: number, x: number) =>
  e0 <= e1 ? THREE.MathUtils.smoothstep(x, e0, e1) : 1 - THREE.MathUtils.smoothstep(x, e1, e0)

/* ---------------------------------------------------------------- hair */

/**
 * Short, tousled women's cut (textured bob / long pixie): volume on top, a side-swept fringe and
 * a choppy hem around the jaw and ears, shorter at the nape. Built procedurally in the same cyan
 * hologram style as the skin.
 * Head (from body_female.glb): y 1.44–1.67, x ±0.09, z −0.10…+0.12, face toward +z.
 */
const HEAD = { c: new THREE.Vector3(0, 1.556, -0.004), r: new THREE.Vector3(0.097, 0.118, 0.112) }

// cheap deterministic "noise" from a direction: tousled strands and a choppy hem
const wobble = (x: number, y: number, z: number) =>
  Math.sin(x * 13.1 + z * 7.3) * 0.5 + Math.sin(y * 17.7 - x * 5.1) * 0.3 + Math.sin(z * 23.3 + y * 9.4) * 0.2

export function makeHair() {
  const geo = new THREE.SphereGeometry(1, 120, 80)
  const pos = geo.attributes.position as THREE.BufferAttribute
  const dir = new Float32Array(pos.count * 3)
  for (let i = 0; i < pos.count; i++) {
    const nx = pos.getX(i)
    const ny = pos.getY(i)
    const nz = pos.getZ(i)
    dir.set([nx, ny, nz], i * 3)
    // volume on top, a soft flare toward the hem (the bob), tousled locks everywhere
    let r = 1.04 + 0.08 * smooth(0.3, 0.95, ny) + 0.07 * smooth(0.1, -0.6, ny) * (1 - 0.6 * smooth(0.0, -0.8, nz))
    // chunky tousled locks (low-frequency), stronger toward the ends
    r += (0.03 + 0.03 * smooth(0.4, -0.4, ny)) * wobble(nx * 1.7, ny * 1.7, nz * 1.7)
    // the fringe sits just in front of the forehead
    r += 0.035 * smooth(0.25, 0.8, nz) * smooth(0.8, 0.45, ny)
    pos.setXYZ(i, HEAD.c.x + nx * HEAD.r.x * r, HEAD.c.y + ny * HEAD.r.y * r, HEAD.c.z + nz * HEAD.r.z * r)
  }
  geo.setAttribute('aDir', new THREE.BufferAttribute(dir, 3))
  geo.computeVertexNormals()
  return geo
}

const HAIR_VERT = /* glsl */ `
  attribute vec3 aDir;
  varying vec3 vN; varying vec3 vV; varying vec3 vD;
  void main() {
    vN = normalize(normalMatrix * normal);
    vec4 mv = modelViewMatrix * vec4(position, 1.0);
    vV = -mv.xyz;
    vD = aDir;
    gl_Position = projectionMatrix * mv;
  }`

/** shared cut: the choppy hem, and the face opening with a side-swept fringe; sets n, ang, edge */
const HAIR_CUT = /* glsl */ `
  vec3 n = normalize(vD);
  float ang = atan(n.x, n.z);                       // 0 = face, ±pi = back
  float chop = 0.07 * sin(ang * 17.0) + 0.05 * sin(ang * 31.0 + 1.3) + 0.03 * sin(ang * 53.0 + 0.4);
  // hem: just below the ears at the sides, shorter at the nape
  float hem = mix(-0.5, -0.32, smoothstep(0.0, -0.9, n.z)) + chop;
  if (n.y < hem) discard;
  // face opening, with a fringe swept to one side (lower over her right brow)
  float fringe = mix(0.34, 0.66, smoothstep(-0.55, 0.45, n.x)) + 0.05 * sin(n.x * 23.0);
  float face = smoothstep(0.22, 0.42, n.z) * step(abs(n.x), 0.66);
  if (face > 0.5 && n.y < fringe) discard;
  float edge = smoothstep(hem, hem + 0.1, n.y) * (face > 0.0 ? smoothstep(fringe, fringe + 0.08, n.y) * face + (1.0 - face) : 1.0);`

/** Hologram strands, drawn additively like the skin. */
export function makeHairMaterial() {
  return new THREE.ShaderMaterial({
    uniforms: { uOpacity: { value: 1 }, uColor: { value: new THREE.Color('#38e8ff') }, uLight: { value: 0 } },
    vertexShader: HAIR_VERT,
    fragmentShader: /* glsl */ `
      uniform float uOpacity; uniform vec3 uColor; uniform float uLight;
      varying vec3 vN; varying vec3 vV; varying vec3 vD;
      void main() {
        ${HAIR_CUT}
        // strands flow from the crown outward and down, with a sweep across the fringe
        float flow = ang * 55.0 + n.y * 8.0 + (n.z > 0.0 ? n.x * 25.0 * smoothstep(0.2, 0.7, n.y) : 0.0);
        float strand = 0.5 + 0.5 * sin(flow + 3.0 * sin(n.y * 7.0 + ang * 5.0) + 2.0 * sin(ang * 11.0));
        float f = pow(1.0 - abs(dot(normalize(vN), normalize(vV))), 2.0);
        float s = smoothstep(0.7, 1.0, strand);
        vec3 col = uColor * (0.1 + f * 1.5 + s * 0.4);
        float a = clamp(0.08 + f * 0.7 + s * 0.18, 0.0, 1.0) * edge * uOpacity;
        gl_FragColor = uLight > 0.5 ? vec4(uColor, clamp(0.06 + f * 0.6 + s * 0.35, 0.0, 1.0) * edge * uOpacity) : vec4(col, a);
      }`,
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
    side: THREE.DoubleSide,
  })
}

/** A dark, mostly opaque layer under the strands, so the brain does not show through the hair. */
export function makeHairBacking() {
  return new THREE.ShaderMaterial({
    uniforms: { uOpacity: { value: 1 }, uLight: { value: 0 } },
    vertexShader: HAIR_VERT,
    fragmentShader: /* glsl */ `
      uniform float uOpacity; uniform float uLight;
      varying vec3 vN; varying vec3 vV; varying vec3 vD;
      void main() {
        ${HAIR_CUT}
        gl_FragColor = vec4(uLight > 0.5 ? vec3(0.985, 0.988, 0.992) : vec3(0.13, 0.145, 0.16), 0.92 * edge * uOpacity);
      }`,
    transparent: true,
    depthWrite: false,
    side: THREE.FrontSide,
  })
}
