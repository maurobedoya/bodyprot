"""Replace the mouse's torso organs with ones segmented from a real micro-CT scan, fitted inside the Lab Mouse.

Source: Rosenhain S. et al., "A preclinical micro-computed tomography database including 3D whole body
organ segmentations", Scientific Data 5:180294 (2018), doi:10.1038/sdata.2018.294. Data CC0:
https://doi.org/10.6084/m9.figshare.c.4224377 (native CT, mouse M01_0.25h, Organ1 labels,
0.28 mm voxels). Only that one scan is needed (a copy is in scratch/mouse_ct_source/M01_0.25h); to fetch it
again without the 4.5 GB zip: python scripts/fetch_zip_member.py https://ndownloader.figshare.com/files/12981293 out
1_nativeCTdata/M01_0.25h/Organ1.img ... (.hdr, .cls, CT280.img/.hdr).

    python scripts/fit_mouse_organs_ct.py <M01 dir> current_dequantized.glb raw.glb
    (then weld + simplify + meshopt as in fit_mouse_skin.py)

Kept from the current model: the Lab Mouse skin (Just8, CC BY 4.0) and the Digimouse brain, eyes, testis,
adrenal, pancreas and masseter (CC BY-SA 4.0). Replaced from the CT: lung, heart, liver, kidney, spleen,
bladder and gut (stomach + intestine, which Digimouse does not label).

Fit: along the body, the CT's bladder and heart centres go onto the current ones; across it, each CT slice's
body outline (belly..back on the midline, flank half-width at mid height) is mapped onto the Lab Mouse's
inner torso at the same place.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import trimesh
from scipy import ndimage
from scipy.ndimage import gaussian_filter1d
from skimage import measure

src, cur_path, out = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
SHAPE = (200, 105, 142)  # z (tail -> neck), y (dorsal -> ventral), x (mouse's right -> left)
lab = np.fromfile(src / "Organ1.img", np.uint8).reshape(SHAPE)  # Organ1: the rounder of the two label sets
ct = np.fromfile(src / "CT280.img", "<i2").reshape(SHAPE)
NAMES = "unclassified|Bone|Lung|Heart|Liver|Intestine|Bladder|Spleen|Stomach|Muscle|Kidneys".split("|")  # Organ1.cls
ID = {n: i for i, n in enumerate(NAMES)}
GROUPS = {
    "lung": ["Lung"],
    "heart": ["Heart"],
    "liver": ["Liver"],
    "kidney": ["Kidneys"],
    "spleen": ["Spleen"],
    "bladder": ["Bladder"],
    "gut": ["Stomach", "Intestine"],
}
REPLACED = set(GROUPS)

# ---- CT body: soft tissue connected to the organs (drops the bed), holes filled per slice
cc, _ = ndimage.label(ct > -350)
keep = np.bincount(cc[lab > 0].ravel()).argmax()
body = cc == keep
for z in range(SHAPE[0]):
    body[z] = ndimage.binary_fill_holes(body[z])

# ---- current model (already in the app frame: nose +x, back +y, mouse's right +z)
cur = {}
for m in trimesh.load(cur_path, force="scene").dump():
    cur[(m.metadata.get("name") or "").split(".")[0]] = m
skin = cur["body"]

def centre(name):
    return cur[name].sample(20000)[:, 0].mean()

def zc(name):
    return np.argwhere(np.isin(lab, [ID[n] for n in GROUPS[name]]))[:, 0].mean()

# along the body: z -> x through bladder and heart
zb, zh = zc("bladder"), zc("heart")
xb, xh = centre("bladder"), centre("heart")
kx = (xh - xb) / (zh - zb)
print(f"axis: z {zb:.0f}->{zh:.0f} maps to x {xb:.3f}->{xh:.3f} ({kx * 1000:.2f} mm-world per voxel)")
zx = lambda z: xb + (z - zb) * kx

# CT body outline per slice
NZ = SHAPE[0]
ct_back, ct_belly, ct_mid, ct_hw = (np.full(NZ, np.nan) for _ in range(4))
for z in range(NZ):
    s = body[z]
    if s.sum() < 50:
        continue
    ys, xs = np.nonzero(s)
    mx = np.median(xs)
    band = np.abs(xs - mx) < 6
    ct_back[z], ct_belly[z] = ys[band].min(), ys[band].max()
    cy = (ct_back[z] + ct_belly[z]) / 2
    mb = np.abs(ys - cy) < 0.2 * (ct_belly[z] - ct_back[z])
    ct_mid[z] = mx
    ct_hw[z] = np.percentile(np.abs(xs[mb] - mx), 97)

def fill(a, s=3):
    ok = ~np.isnan(a)
    return gaussian_filter1d(np.interp(np.arange(len(a)), np.nonzero(ok)[0], a[ok]), s)

ct_back, ct_belly, ct_mid, ct_hw = map(fill, (ct_back, ct_belly, ct_mid, ct_hw))

# Lab Mouse torso at the same x
pts = skin.sample(400000)
hw0 = np.abs(pts[:, 2]).max()
L_back, L_belly, L_hw = (np.full(NZ, np.nan) for _ in range(3))
half = abs(kx) * 1.5
for z in range(NZ):
    p = pts[np.abs(pts[:, 0] - zx(z)) < half]
    mid = p[np.abs(p[:, 2]) < 0.15 * hw0]
    if len(mid) < 10:
        continue
    L_back[z], L_belly[z] = np.percentile(mid[:, 1], 97), np.percentile(mid[:, 1], 3)
    c = (L_back[z] + L_belly[z]) / 2
    band = p[np.abs(p[:, 1] - c) < 0.2 * (L_back[z] - L_belly[z])]
    if len(band) >= 5:
        L_hw[z] = np.percentile(np.abs(band[:, 2]), 95)
L_back, L_belly, L_hw = map(fill, (L_back, L_belly, L_hw))
INSET = 0.9  # keep organs a little inside the skin

def to_world(v):  # v = (z, y, x) voxel coords
    z = np.clip(v[:, 0], 0, NZ - 1)
    cb, ck, cm, cw = (np.interp(z, np.arange(NZ), a) for a in (ct_back, ct_belly, ct_mid, ct_hw))
    lb, lk, lw = (np.interp(z, np.arange(NZ), a) for a in (L_back, L_belly, L_hw))  # back, belly, half-width
    t = (v[:, 1] - cb) / np.maximum(ck - cb, 1e-6)  # 0 at the back, 1 at the belly
    t = 0.5 + (t - 0.5) * INSET
    y = lb + t * (lk - lb)
    lat = (v[:, 2] - cm) / np.maximum(cw, 1e-6) * INSET  # +1 = mouse's left
    return np.stack([zx(v[:, 0]), y, -lat * lw], axis=1)

new = {}
for name, labels in GROUPS.items():
    mask = np.isin(lab, [ID[n] for n in labels])
    f = ndimage.gaussian_filter(np.pad(mask, 4).astype(np.float32), 1.5 if mask.sum() > 20000 else 1.0)
    verts, faces, _, _ = measure.marching_cubes(f, 0.5)
    verts -= 4
    m = trimesh.Trimesh(to_world(verts), faces, process=True)
    if m.volume < 0:
        m.invert()
    parts = m.split(only_watertight=False)
    if len(parts) > 1:
        m = trimesh.util.concatenate([p for p in parts if len(p.faces) > 80])
    print(name, len(m.vertices), "verts", np.round(m.bounds, 3).tolist())
    new[name] = m

# Digimouse organs the CT has no label for, moved next to their new neighbours (shape kept)
def moved(m, target):
    m = m.copy()
    m.apply_translation(target - m.vertices.mean(axis=0))
    return m

kid = new["kidney"].vertices
adrenals = []
for part in cur["adrenal"].split(only_watertight=False):
    side = kid[np.sign(kid[:, 2]) == np.sign(part.vertices[:, 2].mean())]
    top = side[side[:, 0] > np.percentile(side[:, 0], 92)]  # cranial pole of that kidney
    adrenals.append(moved(part, np.array([top[:, 0].max(), np.percentile(side[:, 1], 75), top[:, 2].mean() * 0.85])))
cur["adrenal"] = trimesh.util.concatenate(adrenals)
# pancreas: in the mesentery between the stomach/spleen and the duodenum, dorsal to the gut loops
sp, st = new["spleen"].vertices.mean(axis=0), np.argwhere(lab == ID["Stomach"]).mean(axis=0)
st = to_world(st[None])[0]
pan = cur["pancreas"].copy()
pan.apply_scale(0.8)
cur["pancreas"] = moved(pan, np.array([sp[0] - 0.03, sp[1] - 0.07, (sp[2] + st[2]) / 2 * 0.7]))

scene = trimesh.Scene()
scene.add_geometry(skin, node_name="body", geom_name="body")
for name, m in {**{k: v for k, v in cur.items() if k and k != "body" and k not in REPLACED}, **new}.items():
    scene.add_geometry(m, node_name=name, geom_name=name)
scene.export(out)
