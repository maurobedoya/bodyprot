"""Build frontend/public/models/body_mouse.glb from the Digimouse atlas (CC BY-SA 4.0).

Digimouse: Dogdas B, Stout D, Chatziioannou A, Leahy RM. "Digimouse: a 3D whole body mouse atlas
from CT and cryosection data." Phys Med Biol 52(3):577-587 (2007). https://neuroimage.usc.edu/neuro/Digimouse
Labelled volume: http://neuroimage.usc.edu/mouse_atlas/atlas.zip (atlas_380x992x208.img, 0.1 mm voxels,
one normal nude male mouse).

Needs numpy, scipy, scikit-image and trimesh (a scratch venv is fine):
    python scripts/build_mouse.py atlas_380x992x208.img raw.glb
    npx @gltf-transform/cli weld raw.glb w.glb
    npx @gltf-transform/cli simplify w.glb s.glb --ratio 0.25 --error 0.0008
    npx @gltf-transform/cli meshopt s.glb frontend/public/models/body_mouse.glb --level medium

Each organ group becomes one node (names match frontend/src/lib/organs.ts). The mouse is scaled up
16x so it reads at the same size as the human bodies (about 1.4 m nose to tail base), head toward
+x, back up (+y), resting on y = 0, centred on x/z.
"""
from __future__ import annotations

import sys

import numpy as np
import trimesh
from scipy import ndimage
from skimage import measure

src, out = sys.argv[1], sys.argv[2]
VOX = 1e-4 * 16  # 0.1 mm voxels, scaled 16x
a = np.fromfile(src, dtype=np.uint8).reshape((208, 992, 380)).transpose(2, 1, 0)  # a[x, y, z]
# volume axes: x = left/right, y = nose (low) -> tail (high), z = ventral (low) -> dorsal (high)

GROUPS = {
    "body": None,  # everything that is not background
    "brain": [4, 5, 6, 7, 8, 10],
    "retina": [3],
    "heart": [9],
    "lung": [21],
    "liver": [18],
    "pancreas": [17],
    "kidney": [19],
    "spleen": [16],
    "gut": [15],  # stomach (the atlas has no intestine label)
    "bladder": [13],
    "testis": [14],
    "adrenal": [20],
    "muscle": [11],  # masseter
}

body = a > 0
ys, zs = np.nonzero(body.any(axis=0))
xs = np.nonzero(body.any(axis=(1, 2)))[0]
cy, cx, z0 = (ys.min() + ys.max()) / 2, (xs.min() + xs.max()) / 2, zs.min()

# which side is the mouse's right? the spleen lies on the left
spleen_x = np.argwhere(a == 16)[:, 0].mean()
flip = 1.0 if spleen_x > cx else -1.0  # volume +x is the left side when the spleen is at +x


def to_world(v: np.ndarray) -> np.ndarray:
    x, y, z = v[:, 0], v[:, 1], v[:, 2]
    # three.js: +x = nose, +y = dorsal, +z = the mouse's right side
    return np.stack([-(y - cy) * VOX, (z - z0) * VOX, -flip * (x - cx) * VOX], axis=1)


scene = trimesh.Scene()
for name, labels in GROUPS.items():
    mask = body if labels is None else np.isin(a, labels)
    if not mask.any():
        continue
    sigma, step = (2.0, 2) if name == "body" else (1.0, 1)
    f = ndimage.gaussian_filter(np.pad(mask, 3).astype(np.float32), sigma)
    verts, faces, _, _ = measure.marching_cubes(f, 0.5, step_size=step)
    verts -= 3
    m = trimesh.Trimesh(to_world(verts), faces[:, ::-1] if flip > 0 else faces, process=True)
    if labels is not None:  # drop specks
        parts = m.split(only_watertight=False)
        m = trimesh.util.concatenate([p for p in parts if len(p.faces) > 60]) if len(parts) > 1 else m
    print(name, len(m.vertices), "verts", np.round(m.bounds, 3).tolist())
    scene.add_geometry(m, node_name=name, geom_name=name)
scene.export(out)
