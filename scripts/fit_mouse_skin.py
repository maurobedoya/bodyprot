"""Put the Digimouse organs inside the "Lab Mouse" surface model and write a new body_mouse.glb.

Lab Mouse by Just8, CC BY 4.0: https://sketchfab.com/3d-models/lab-mouse-b8817926c0c74e43b6664a3fb0f76960
Digimouse organs (CC BY-SA 4.0) come from the current body_mouse.glb, built by scripts/build_mouse.py.

    npx @gltf-transform/cli copy frontend/public/models/body_mouse.glb /tmp/dec_mouse.glb   # un-meshopt
    python scripts/fit_mouse_skin.py scratch/lab_mouse/scene.gltf /tmp/dec_mouse.glb raw.glb
    npx @gltf-transform/cli weld raw.glb w.glb && npx @gltf-transform/cli meshopt w.glb frontend/public/models/body_mouse.glb

Frame: nose toward +x, back up (+y), feet on y = 0. The Lab Mouse is scaled so its nose-to-tail-base
length equals the Digimouse body; each Digimouse organ is then warped slice by slice along x, mapping
the Digimouse torso (belly..back on the midline, flank width at mid height) onto the Lab Mouse torso.
"""
from __future__ import annotations

import sys

import numpy as np
import trimesh
from scipy.ndimage import gaussian_filter1d

lab_path, dm_path, out = sys.argv[1:4]

lab = trimesh.load(lab_path, force="scene").to_geometry()
lab = trimesh.Trimesh(lab.vertices, lab.faces, process=False)
v = lab.vertices.copy()
v = np.stack([v[:, 2], v[:, 1], -v[:, 0]], axis=1)  # rotate 90 deg about y: head (+z) -> +x

dm = trimesh.load(dm_path, force="scene")
organs = {}
for node in dm.graph.nodes_geometry:
    T, gname = dm.graph[node]
    g = dm.geometry[gname].copy()
    g.apply_transform(T)
    organs[gname] = g
dbody = organs.pop("body")
dv = dbody.sample(300000)  # dense surface points: vertex spacing is uneven
d_lo, d_hi = dv[:, 0].min(), dv[:, 0].max()

# --- find the Lab Mouse tail base: going back from the hips, where the body gets thin
BINS = 200
def profile(pts, lo, hi, fn):
    edges = np.linspace(lo, hi, BINS + 1)
    idx = np.clip(np.digitize(pts[:, 0], edges) - 1, 0, BINS - 1)
    out = np.full(BINS, np.nan)
    for b in range(BINS):
        p = pts[idx == b]
        if len(p) >= 3:
            out[b] = fn(p)
    # fill gaps, smooth
    ok = ~np.isnan(out)
    out = np.interp(np.arange(BINS), np.nonzero(ok)[0], out[ok])
    return gaussian_filter1d(out, 3), (edges[:-1] + edges[1:]) / 2

vs = trimesh.Trimesh(v, lab.faces, process=False).sample(300000)
l_lo, l_hi = v[:, 0].min(), v[:, 0].max()
height, xc = profile(vs, l_lo, l_hi, lambda p: p[:, 1].max() - p[:, 1].min())
hmax = height.max()
peak = int(np.argmax(height))
tail_bins = np.nonzero(height[:peak] < 0.35 * hmax)[0]
tail_base = xc[tail_bins.max()] if len(tail_bins) else l_lo
print("lab x range", round(l_lo, 3), round(l_hi, 3), "tail base", round(tail_base, 3))

# scale + place: tail base -> d_lo, nose -> d_hi, feet on y = 0, centred on z
k = (d_hi - d_lo) / (l_hi - tail_base)
def place(a):
    a = a * k
    a[:, 0] += d_lo - tail_base * k
    return a
y0, zc = v[:, 1].min() * k, (v[:, 2].max() + v[:, 2].min()) / 2 * k
v, vs = place(v), place(vs)
for a in (v, vs):
    a[:, 1] -= y0
    a[:, 2] -= zc

def torso(pts):
    """Per-slice belly, back and half-width along x, from the midline and mid-height band."""
    halfw0 = np.abs(pts[:, 2]).max()
    mid = pts[np.abs(pts[:, 2]) < 0.18 * halfw0]
    back, _ = profile(mid, d_lo, d_hi, lambda p: np.percentile(p[:, 1], 97))
    belly, _ = profile(mid, d_lo, d_hi, lambda p: np.percentile(p[:, 1], 3))
    edges = np.linspace(d_lo, d_hi, BINS + 1)
    centre = (back + belly) / 2
    idx = np.clip(np.digitize(pts[:, 0], edges) - 1, 0, BINS - 1)
    hw = np.full(BINS, np.nan)
    for b in range(BINS):
        p = pts[idx == b]
        band = p[np.abs(p[:, 1] - centre[b]) < 0.2 * (back[b] - belly[b])]
        if len(band) >= 3:
            hw[b] = np.percentile(np.abs(band[:, 2]), 95)
    ok = ~np.isnan(hw)
    hw = gaussian_filter1d(np.interp(np.arange(BINS), np.nonzero(ok)[0], hw[ok]), 3)
    return belly, back, hw

D = torso(dv)
L = torso(vs)
xs = (np.linspace(d_lo, d_hi, BINS + 1)[:-1] + np.linspace(d_lo, d_hi, BINS + 1)[1:]) / 2

def warp(p):
    x = np.clip(p[:, 0], d_lo, d_hi)
    db, dk, dw = (np.interp(x, xs, a) for a in D)
    lb, lk, lw = (np.interp(x, xs, a) for a in L)
    t = (p[:, 1] - db) / np.maximum(dk - db, 1e-6)
    y = lb + t * (lk - lb)
    z = p[:, 2] * lw / np.maximum(dw, 1e-6)
    return np.stack([p[:, 0], y, z], axis=1)

scene = trimesh.Scene()
skin = trimesh.Trimesh(v, lab.faces, process=True)
scene.add_geometry(skin, node_name="body", geom_name="body")
print("body", np.round(skin.bounds, 3).tolist())
for name, g in organs.items():
    m = trimesh.Trimesh(warp(g.vertices), g.faces, process=False)
    scene.add_geometry(m, node_name=name, geom_name=name)
    print(name, np.round(m.bounds, 3).tolist())
scene.export(out)

# marker points used in frontend/src/lib/organs.ts (Digimouse frame -> fitted frame)
MARKERS = {
    "spinal_cord": [[0.26, 0.2, 0], [0.12, 0.23, 0], [-0.02, 0.25, 0], [-0.16, 0.26, 0], [-0.3, 0.25, 0], [-0.44, 0.22, 0]],
    "drg": [[0.12, 0.215, 0.035], [0.12, 0.215, -0.035], [-0.02, 0.235, 0.035], [-0.02, 0.235, -0.035], [-0.16, 0.245, 0.035], [-0.16, 0.245, -0.035]],
}
for k, pts in MARKERS.items():
    print(k, np.round(warp(np.array(pts, float)), 3).tolist())
