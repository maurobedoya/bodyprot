/** Organ catalogue shared by the atlas and the evidence mapping. */

export type Sex = 'female' | 'male'
/** the bodies the atlas can show: the two human reference bodies, and a mouse */
export type Body = Sex | 'mouse'
export type Species = 'human' | 'mouse'
type V3 = [number, number, number]

export type OrganDef = {
  id: string
  label: string
  aliases: string[]
  /** mesh node name inside /models/body_{female,male,mouse}.glb (default: the organ id) */
  mesh?: string
  /** marker positions (model metres, per body) for organs without a dedicated mesh */
  markers?: Partial<Record<Body, V3[]>>
  /** organ exists in one body only */
  sex?: Sex
}

// Marker positions come from the printout of scripts/build_body.py (kidney tops, thoracic cord
// segments, prostate) for each body.
export const ORGANS: OrganDef[] = [
  { id: 'brain', label: 'Brain', mesh: 'brain', aliases: ['brain', 'cerebr', 'cerebell', 'cortex', 'hippocamp', 'hypothalam', 'thalam', 'striatum', 'amygdala'] },
  { id: 'retina', label: 'Eye / retina', mesh: 'retina', aliases: ['retina', 'photoreceptor', 'ocular', 'eye'] },
  {
    id: 'spinal_cord',
    label: 'Spinal cord',
    mesh: 'spinal_cord',
    aliases: ['spinal'],
    // the mouse atlas has no cord label: points along the back, inside the spine (Digimouse frame)
    markers: { mouse: [[0.26, 0.546, 0], [0.12, 0.533, 0], [-0.02, 0.57, 0], [-0.16, 0.625, 0], [-0.3, 0.636, 0], [-0.44, 0.591, 0]] },
  },
  {
    id: 'drg',
    label: 'Dorsal root ganglia',
    aliases: ['drg', 'dorsal root', 'peripheral nerve', 'sensory neuron', 'trigeminal', 'peripheral'],
    markers: {
      male: [
        [-0.038, 1.492, -0.057],
        [0.026, 1.492, -0.057],
        [-0.036, 1.392, -0.082],
        [0.028, 1.392, -0.082],
        [-0.03, 1.311, -0.076],
        [0.034, 1.311, -0.076],
      ],
      mouse: [
        [0.12, 0.51, -0.055],
        [0.12, 0.51, 0.055],
        [-0.02, 0.546, -0.043],
        [-0.02, 0.546, 0.043],
        [-0.16, 0.6, -0.036],
        [-0.16, 0.6, 0.036],
      ],
      female: [
        [-0.033, 1.342, -0.071],
        [0.031, 1.342, -0.071],
        [-0.032, 1.258, -0.082],
        [0.032, 1.258, -0.082],
        [-0.03, 1.175, -0.092],
        [0.034, 1.175, -0.092],
      ],
    },
  },
  { id: 'heart', label: 'Heart', mesh: 'heart', aliases: ['heart', 'cardiac', 'atrium', 'atrial', 'myocard'] },
  { id: 'lung', label: 'Lung', mesh: 'lung', aliases: ['lung', 'pulmonary', 'airway', 'alveol', 'bronch'] },
  { id: 'breast', label: 'Breast', mesh: 'breast', sex: 'female', aliases: ['breast', 'mammary', 'lactat'] },
  { id: 'liver', label: 'Liver', mesh: 'liver', aliases: ['liver', 'hepat'] },
  { id: 'pancreas', label: 'Pancreas', mesh: 'pancreas', aliases: ['pancrea', 'islet', 'beta cell'] },
  { id: 'kidney', label: 'Kidney', mesh: 'kidney', aliases: ['kidney', 'renal', 'nephron'] },
  {
    id: 'adrenal',
    label: 'Adrenal gland',
    aliases: ['adrenal'],
    markers: {
      male: [
        [-0.059, 1.279, -0.017],
        [0.077, 1.279, -0.017],
      ],
      female: [
        [-0.068, 1.105, -0.043],
        [0.084, 1.105, -0.043],
      ],
    },
  },
  { id: 'spleen', label: 'Spleen', mesh: 'spleen', aliases: ['spleen', 'splenic'] },
  { id: 'gut', label: 'Gut', mesh: 'gut', aliases: ['gut', 'intestin', 'stomach', 'colon', 'gastric', 'enteric', 'bowel', 'duoden'] },
  { id: 'bladder', label: 'Bladder', mesh: 'bladder', aliases: ['bladder', 'urothel'] },
  { id: 'uterus', label: 'Uterus', mesh: 'uterus', sex: 'female', aliases: ['uter', 'endometri', 'myometri', 'cervix', 'cervical epith', 'placent', 'decidu'] },
  { id: 'ovary', label: 'Ovary', mesh: 'ovary', sex: 'female', aliases: ['ovar', 'oocyte', 'granulosa', 'theca', 'fallopian', 'oviduct'] },
  { id: 'prostate', label: 'Prostate', mesh: 'prostate', sex: 'male', aliases: ['prostat'] },
  {
    id: 'testis',
    label: 'Testis',
    sex: 'male',
    aliases: ['testis', 'testes', 'testic', 'sertoli', 'leydig', 'sperm', 'epididym', 'germ cell'],
    markers: {
      male: [
        [-0.025, 0.83, 0.04],
        [0.031, 0.83, 0.04],
      ],
    },
  },
  { id: 'muscle', label: 'Skeletal muscle', mesh: 'muscle', aliases: ['muscle', 'myocyte', 'myotube'] },
  { id: 'skin', label: 'Skin', mesh: 'body', aliases: ['skin', 'keratinocyte', 'dermis', 'epiderm'] },
]

// specific terms first so "adrenal cortex" / "renal cortex" don't land in the brain
// 'follic' would also catch hair follicles; 'cervical' alone would catch the cervical spine
const FIRST = ['adrenal', 'kidney', 'retina', 'spinal_cord', 'drg']
const MATCH_ORDER = [...ORGANS].sort((a, b) => Number(!FIRST.includes(a.id)) - Number(!FIRST.includes(b.id)))

export const ORGAN_BY_ID = Object.fromEntries(ORGANS.map((o) => [o.id, o]))

export function mapOrgan(text: string | null | undefined): string | null {
  const t = (text || '').toLowerCase()
  if (!t) return null
  for (const o of MATCH_ORDER) if (o.aliases.some((a) => t.includes(a))) return o.id
  return null
}

export function organLabel(id: string | null) {
  return (id && ORGAN_BY_ID[id]?.label) || (id ?? '').replace(/_/g, ' ')
}

/** node name of an organ's mesh in a body GLB */
export const meshOf = (o: OrganDef) => o.mesh ?? o.id

/** Findings from mouse (or murine) work go on the mouse; everything else on the human bodies. Mixed
 *  ones ("human/mouse") go on both. */
export function speciesOf(text: string | null | undefined): { human: boolean; mouse: boolean } {
  const t = (text ?? '').toLowerCase()
  const mouse = /mouse|mice|murine|mus musculus/.test(t)
  const onlyMouse = mouse && !/human|homo|patient|rat\b|rats\b|mammal|zebrafish|xenopus|cell line|hek|cho/.test(t)
  return { human: !onlyMouse, mouse }
}
