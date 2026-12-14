import * as THREE from 'three'

export type HoloUniforms = {
  uReveal: { value: number }
  uScanY: { value: number }
  uRim: { value: number }
  uTime: { value: number }
  uScanAmt: { value: number }
  /** 1 on a white page: edges turn to ink instead of light */
  uLight: { value: number }
}

/**
 * MeshStandardMaterial with a few "hologram" extras injected:
 *  - fresnel rim glow in the vertex colour
 *  - a horizontal scan band that sweeps through world space
 *  - an optional build-in reveal driven by a per-vertex `aProgress` attribute
 */
export function makeHoloMaterial(opts: { reveal?: boolean; vertexColors?: boolean; color?: string } = {}) {
  const uniforms: HoloUniforms = {
    uReveal: { value: opts.reveal ? 0 : 2 },
    uScanY: { value: -100 },
    uRim: { value: 0.9 },
    uTime: { value: 0 },
    uScanAmt: { value: 0.55 },
    uLight: { value: 0 },
  }
  const mat = new THREE.MeshStandardMaterial({
    vertexColors: opts.vertexColors ?? true,
    color: opts.color ?? '#ffffff',
    roughness: 0.32,
    metalness: 0.15,
  })
  mat.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, uniforms)
    shader.vertexShader = shader.vertexShader
      .replace(
        '#include <common>',
        `#include <common>
attribute float aProgress;
varying float vProgress;
varying vec3 vWorldPos;`,
      )
      .replace(
        '#include <begin_vertex>',
        `#include <begin_vertex>
vProgress = aProgress;
vWorldPos = (modelMatrix * vec4(transformed, 1.0)).xyz;`,
      )
    shader.fragmentShader = shader.fragmentShader
      .replace(
        '#include <common>',
        `#include <common>
uniform float uReveal;
uniform float uScanY;
uniform float uRim;
uniform float uTime;
uniform float uScanAmt;
uniform float uLight;
varying float vProgress;
varying vec3 vWorldPos;`,
      )
      .replace(
        'void main() {',
        `void main() {
  if (vProgress > uReveal) discard;`,
      )
      .replace(
        '#include <emissivemap_fragment>',
        `#include <emissivemap_fragment>
{
  vec3 baseCol = diffuseColor.rgb;
  float fres = pow(1.0 - clamp(abs(dot(normalize(vNormal), normalize(vViewPosition))), 0.0, 1.0), 2.2);
  float band = smoothstep(0.55, 0.0, abs(vWorldPos.y - uScanY));
  float front = smoothstep(0.035, 0.0, uReveal - vProgress);
  if (uLight > 0.5) {
    // illustration look: saturated body, inked silhouette, warm scan line
    diffuseColor.rgb = mix(baseCol, baseCol * 0.18, clamp(fres * 1.35 * uRim, 0.0, 1.0));
    totalEmissiveRadiance += baseCol * 0.22 * (1.0 - fres);
    totalEmissiveRadiance += vec3(1.0, 0.55, 0.12) * band * uScanAmt * 0.45;
    totalEmissiveRadiance += vec3(1.0, 0.5, 0.1) * front * 1.4;
  } else {
    totalEmissiveRadiance += baseCol * fres * uRim + baseCol * 0.08 * uRim;
    totalEmissiveRadiance += vec3(0.35, 0.95, 1.0) * band * uScanAmt;
    totalEmissiveRadiance += vec3(0.7, 1.0, 1.0) * front * 2.5;
  }
}`,
      )
  }
  // distinct program per material instance (uniform objects differ)
  mat.customProgramCacheKey = () => 'holo-v1'
  return { material: mat, uniforms }
}

/** Soft round sprite for point clouds. */
let spriteTex: THREE.Texture | null = null
export function glowSprite() {
  if (spriteTex) return spriteTex
  const c = document.createElement('canvas')
  c.width = c.height = 64
  const g = c.getContext('2d')!
  const grd = g.createRadialGradient(32, 32, 0, 32, 32, 32)
  grd.addColorStop(0, 'rgba(255,255,255,1)')
  grd.addColorStop(0.25, 'rgba(255,255,255,0.65)')
  grd.addColorStop(1, 'rgba(255,255,255,0)')
  g.fillStyle = grd
  g.fillRect(0, 0, 64, 64)
  spriteTex = new THREE.CanvasTexture(c)
  return spriteTex
}
