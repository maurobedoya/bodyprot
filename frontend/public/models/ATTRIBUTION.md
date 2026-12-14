# 3D anatomy attribution

The atlas shows two bodies side by side, so sex-specific organs (uterus, ovary, breast, prostate,
testis) each have a home. Both are derived from the **Human Reference Atlas (HRA) 3D Reference Organ
Sets** (HuBMAP), licensed **CC BY 4.0**.

`body_male.glb`: HRA **united male v1.8**. Body surface and organs come from the Visible Human Male, so
the skin and every organ belong to one consistent body.
- Dataset: https://lod.humanatlas.io/ref-organ/united-male/v1.8
- Source GLB: https://cdn.humanatlas.io/digital-objects/ref-organ/united-male/v1.8/assets/3d-vh-m-united.glb

`body_female.glb`: HRA **united female v1.5** (Kristen Browne and Heidi Schlehlein, 2023,
https://doi.org/10.48539/HBM352.BTSQ.586). Body surface and organs come from the Visible Human Female.
v1.5 is used rather than v1.9 because v1.9 drops the liver, pancreas and gut.
- Dataset: https://lod.humanatlas.io/ref-organ/united-female/v1.5

The brain geometry in both sets comes from the Allen Human Reference Atlas, distributed by HRA under
the same license. License: https://creativecommons.org/licenses/by/4.0/

`body_female_skin.glb`: the female's outer body is the **realistic female** from Blender Studio's
**Human Base Meshes** bundle v1.4.1 (Blender Studio and community contributions), released under
**CC0 1.0** (public domain; no attribution required, credited here anyway).
- Download: https://www.blender.org/download/demo/ (Asset Bundles, Human Base Meshes)
- Adaptations: multires level 2, interior mouth cavity removed, eyeballs joined, scaled to the HRA
  donor's height (1.666 m), welded, simplified and meshopt-compressed. Rebuild with
  `scripts/build_female_skin.py` (see its docstring). The HRA female organs are fitted inside her at
  load time (`frontend/src/lib/bodyShape.ts`); the HRA female skin is not shown.

`body_mouse.glb`: the mouse's outer surface is **"Lab Mouse"** by Just8
(https://sketchfab.com/3d-models/lab-mouse-b8817926c0c74e43b6664a3fb0f76960), licensed **CC BY 4.0**
(https://creativecommons.org/licenses/by/4.0/). Adapted: rotated, scaled, textures dropped, rendered as a
hologram shell; rebuild with `scripts/fit_mouse_skin.py`.

The mouse's chest and belly organs (lungs, heart, liver, kidneys, spleen, bladder, and stomach plus
intestine as "gut") come from a real micro-CT scan with expert organ segmentations: Rosenhain S,
Magnuska ZA, Yamoah GG, et al. "A preclinical micro-computed tomography database including 3D whole body
organ segmentations." Scientific Data 5:180294 (2018), https://doi.org/10.1038/sdata.2018.294.
Data released **CC0** on figshare (https://doi.org/10.6084/m9.figshare.c.4224377); we use mouse
M01_0.25h, label set Organ1. Adaptations: surfaces extracted with marching cubes after light smoothing,
then fitted slice by slice inside the Lab Mouse torso. Rebuild with `scripts/fit_mouse_organs_ct.py`.

The mouse brain, eyes, pancreas, testes, adrenals and masseter (as muscle) are from **Digimouse**
(Biomedical Imaging Group, USC), licensed **CC BY-SA 4.0**.
Dogdas B, Stout D, Chatziioannou AF, Leahy RM. "Digimouse: a 3D whole body mouse atlas from CT and
cryosection data." Phys Med Biol 52(3):577-587 (2007). https://neuroimage.usc.edu/neuro/Digimouse
- Adaptations: surfaces extracted from the labelled volume (`scripts/build_mouse.py`), warped to sit inside
  the Lab Mouse (`scripts/fit_mouse_skin.py`); pancreas and adrenals then moved next to the micro-CT
  spleen and kidneys. Scaled 16x, simplified and meshopt-compressed. Under the ShareAlike term these
  adapted meshes are also CC BY-SA 4.0.

Adaptations for BodyProt: meshes grouped into one node per organ (skin, brain, eyes, spinal cord, heart,
lungs, liver, pancreas, kidneys, gut, spleen, bladder, thigh muscle, plus uterus, ovaries and breasts
in the female and prostate in the male), moved so the feet rest on y=0, normals dropped (recomputed in
the app), vertices welded, simplified with meshoptimizer, and meshopt-compressed with glTF-Transform.
Rebuild with `scripts/build_body.py {male|female} <source.glb> <out.glb>` (see its docstring).
Adrenal, testis and dorsal-root-ganglion markers in `frontend/src/lib/organs.ts` are placed per body
from the positions that script prints.

Protein structures are fetched at runtime from RCSB PDB (https://www.rcsb.org, CC0) and
AlphaFold DB (https://alphafold.ebi.ac.uk, EMBL-EBI / Google DeepMind, CC BY 4.0). Please cite
AlphaFold (Jumper et al., Nature 2021; Varadi et al., NAR 2024) when using predicted models.
