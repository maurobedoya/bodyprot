/** About BodyProt, with every credit the models and data require (CC BY needs attribution). */
const CREDITS: Array<{ what: string; who: string; license: string; href: string }> = [
  {
    what: 'Human organs',
    who: 'Human Reference Atlas 3D Reference Organs (HuBMAP)',
    license: 'CC BY 4.0',
    href: 'https://humanatlas.io/3d-reference-library',
  },
  {
    what: 'Female body surface',
    who: 'Human Base Meshes v1.4.1, Blender Studio',
    license: 'CC0',
    href: 'https://www.blender.org/download/demo-files/',
  },
  {
    what: 'Mouse body surface',
    who: '“Lab Mouse” by Just8 (Sketchfab), adapted',
    license: 'CC BY 4.0',
    href: 'https://sketchfab.com/3d-models/lab-mouse-b8817926c0c74e43b6664a3fb0f76960',
  },
  {
    what: 'Mouse chest and belly organs',
    who: 'Micro-CT organ segmentations, Rosenhain et al., Scientific Data 2018',
    license: 'CC0',
    href: 'https://doi.org/10.1038/sdata.2018.294',
  },
  {
    what: 'Mouse brain, eyes and glands',
    who: 'Digimouse, Dogdas et al., Phys Med Biol 2007 (USC), adapted',
    license: 'CC BY-SA 4.0',
    href: 'https://neuroimage.usc.edu/neuro/Digimouse',
  },
  {
    what: 'Protein structures',
    who: 'RCSB PDB and AlphaFold DB (EMBL-EBI / Google DeepMind)',
    license: 'CC BY 4.0',
    href: 'https://alphafold.ebi.ac.uk',
  },
]

export function About({ onClose }: { onClose: () => void }) {
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal glass about" role="dialog" aria-label="About BodyProt" onClick={(e) => e.stopPropagation()}>
        <button className="modal-x" onClick={onClose} aria-label="Close">
          ×
        </button>
        <div className="about-head">
          <img className="logo-dark" src="/logo-dark.png" width="44" height="44" alt="" />
          <img className="logo-light" src="/logo-light.png" width="44" height="44" alt="" />
          <div>
            <h2>BodyProt</h2>
            <div className="eyebrow">Long-context protein atlas</div>
          </div>
        </div>
        <p className="muted small">
          BodyProt gives a whole folder of papers to Savant (SubQ) and maps every protein localization it finds onto organs,
          cells and 3D structures, each with its quote, DOI and page.
        </p>
        <div className="eyebrow">Credits and licenses</div>
        <ul className="about-credits">
          {CREDITS.map((c) => (
            <li key={c.what}>
              <span className="muted xs">{c.what}</span>
              <a href={c.href} target="_blank" rel="noreferrer">
                {c.who}
              </a>
              <span className="mono xs">{c.license}</span>
            </li>
          ))}
        </ul>
        <p className="muted xs">Full details and the changes made to each model are in public/models/ATTRIBUTION.md.</p>
      </div>
    </div>
  )
}
