"""Build frontend/public/models/body_male.glb and body_female.glb from the HRA united reference
organ sets (HuBMAP, CC BY 4.0): each one coherent Visible Human body with its own organs in place.

    male   v1.8: https://cdn.humanatlas.io/digital-objects/ref-organ/united-male/v1.8/assets/3d-vh-m-united.glb   (~218 MB)
    female v1.5: https://cdn.humanatlas.io/digital-objects/ref-organ/united-female/v1.5/assets/3d-vh-f-united.glb (~212 MB)
    (female v1.5 because later female releases dropped liver, pancreas and gut)

Usage (backend venv has numpy), for SEX in male / female:
    python scripts/build_body.py SEX 3d-vh-?-united.glb raw.glb
    npx @gltf-transform/cli weld raw.glb w.glb
    npx @gltf-transform/cli simplify w.glb s.glb --ratio 0.1 --error 0.0008
    npx @gltf-transform/cli meshopt s.glb frontend/public/models/body_SEX.glb --level medium

Normals are left out on purpose: source normals differ per submesh, which stops `weld` from
merging vertices and `simplify` from reducing them; the app computes smooth normals at load.

Writes one node per organ group (names match frontend/src/lib/organs.ts), metres, Y-up, feet on
y=0, centred on x/z. Prints marker positions for organs that have no mesh (adrenal, DRG).
The previous female build is scripts/build_body_female_v15.py.
"""
from __future__ import annotations

import json
import re
import struct
import sys

import numpy as np

SEX, src, out = sys.argv[1], sys.argv[2], sys.argv[3]
assert SEX in ("male", "female")
P = "VH_M" if SEX == "male" else "VH_F"

with open(src, "rb") as f:
    magic, _ver, _len = struct.unpack("<III", f.read(12))
    assert magic == 0x46546C67, "not a GLB"
    jl, _ = struct.unpack("<II", f.read(8))
    G = json.loads(f.read(jl))
    bl, _ = struct.unpack("<II", f.read(8))
    BIN = f.read(bl)

COMP = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def accessor(i: int) -> np.ndarray:
    a = G["accessors"][i]
    bv = G["bufferViews"][a["bufferView"]]
    dt = np.dtype(COMP[a["componentType"]])
    n = NCOMP[a["type"]]
    off = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    stride = bv.get("byteStride") or dt.itemsize * n
    if stride == dt.itemsize * n:
        arr = np.frombuffer(BIN, dt, a["count"] * n, off).reshape(-1, n)
    else:
        raw = np.frombuffer(BIN, np.uint8, stride * (a["count"] - 1) + dt.itemsize * n, off)
        arr = np.lib.stride_tricks.as_strided(raw, (a["count"], n * dt.itemsize), (stride, 1)).copy().view(dt).reshape(-1, n)
    if a.get("normalized") and dt != np.float32:
        arr = arr.astype(np.float32) / np.iinfo(dt).max
    return arr


def local(n: dict) -> np.ndarray:
    if "matrix" in n:
        return np.array(n["matrix"], dtype=np.float64).reshape(4, 4).T
    T = np.eye(4)
    if "translation" in n:
        T[:3, 3] = n["translation"]
    R = np.eye(4)
    if "rotation" in n:
        x, y, z, w = n["rotation"]
        R[:3, :3] = [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    S = np.eye(4)
    if "scale" in n:
        S[0, 0], S[1, 1], S[2, 2] = n["scale"]
    return T @ R @ S


nodes = G["nodes"]
world: dict[int, np.ndarray] = {}
path: dict[int, list[str]] = {}


def walk(i: int, parent: np.ndarray, names: list[str]) -> None:
    world[i] = parent @ local(nodes[i])
    path[i] = names + [nodes[i].get("name", "")]
    for c in nodes[i].get("children", []):
        walk(c, world[i], path[i])


for r in G["scenes"][G.get("scene", 0)]["nodes"]:
    walk(r, np.eye(4), [])

BRAIN_EXCL = re.compile(
    r"ventricle|nucle|thalam|caudate|putamen|pallid|amygd|hippocamp|fornix|commissure|callosum|white_matter|claustrum|tract|"
    r"radiation|canal|aqueduct|septal|basal_forebrain|zona|HTH|habenul|pineal|geniculate|stria|substantia|tegmentum|colliculus|"
    r"pretectal|olive|insul|subthalamic|mammill|piriform|olfactory|accumbens|hypothalamus|limen|ambiens|bed_nucleus",
    re.I,
)
VESSEL = re.compile(r"arter|vein|vena|aorta|vascul|duct|nerve|valve|papillary|branch|sinus|lymph", re.I)


def under(p: list[str], root: str) -> bool:
    return root in p


GROUPS = {
    "body": lambda p, n: n == f"{P}_skin",
    "brain": lambda p, n: n.startswith("Allen_") and not BRAIN_EXCL.search(n) and not any(BRAIN_EXCL.search(x) for x in p),
    "retina": lambda p, n: re.search(rf"{P}_(sclera|cornea|iris|lens|retina)(_of_eye)?_[LR]$", n) is not None,
    "spinal_cord": lambda p, n: under(p, f"{P}_spinal_cord") and "segment" in n,
    "heart": lambda p, n: under(p, f"{P}_heart") and not VESSEL.search(n) and not re.search(r"coronary|interventricular_branch|marginal|circumflex", n, re.I),
    "lung": lambda p, n: under(p, f"{P}_lungs") and n.endswith("bronchopulmonary_segment"),
    "liver": lambda p, n: re.search(r"liver_capsule$|capsule_of_the_liver$", n) is not None,
    "pancreas": lambda p, n: under(p, f"{P}_pancreas") and re.search(r"(body|tail|head|neck)_of_pancreas$|u?c?inate", n) is not None,
    "kidney": lambda p, n: re.search(rf"{P}_kidney_capsule_[LR]$", n) is not None,
    "gut": lambda p, n: re.search(r"_colon$|caecum|cecum|rectum|duodenum|jejenum|jejunum|ileum|appendix", n, re.I) is not None
    and n != f"{P}_colon" and not VESSEL.search(n),
    "muscle": lambda p, n: re.search(rf"{P}_rectus_femoris_[LR]$", n) is not None,
    "spleen": lambda p, n: n == f"{P}_spleen" or (under(p, f"{P}_spleen") and "surface" in n),
    "bladder": lambda p, n: n == f"{P}_urinary_bladder" or (under(p, f"{P}_urinary_bladder") and "fundus" in n),
    # sex-specific
    "uterus": lambda p, n: SEX == "female" and under(p, f"{P}_uterus") and re.search(r"wall|body|fundus|cervix$|segment|cornua", n) is not None,
    "ovary": lambda p, n: SEX == "female" and re.search(r"(left|right)_ovary$", n) is not None,
    "breast": lambda p, n: SEX == "female" and re.search(r"mammary_lobes_[LR]$", n) is not None,
    "prostate": lambda p, n: SEX == "male" and re.search(r"(peripheral|transition|central)_zone_+of_prostate|apex_of_prostate|base_of_prostate", n) is not None,
}


def mesh_arrays(ni: int):
    m = G["meshes"][nodes[ni]["mesh"]]
    W = world[ni]
    Nm = np.linalg.inv(W[:3, :3]).T
    for prim in m["primitives"]:
        if prim.get("mode", 4) != 4:
            continue
        P = accessor(prim["attributes"]["POSITION"]).astype(np.float64)
        P = (P @ W[:3, :3].T) + W[:3, 3]
        if "NORMAL" in prim["attributes"]:
            N = accessor(prim["attributes"]["NORMAL"]).astype(np.float64) @ Nm.T
            N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-9)
        else:
            N = np.zeros_like(P)
        I = accessor(prim["indices"]).reshape(-1) if "indices" in prim else np.arange(len(P))
        yield P, N, I.astype(np.uint32)


groups: dict[str, list] = {g: [] for g in GROUPS}
picked: dict[str, list[str]] = {g: [] for g in GROUPS}
for ni, n in enumerate(nodes):
    if "mesh" not in n:
        continue
    name = n.get("name", "")
    for gid, pred in GROUPS.items():
        if pred(path[ni][:-1], name):
            groups[gid].extend(mesh_arrays(ni))
            picked[gid].append(name)
            break

# frame: HRA is metres, Y-up. Put feet on y=0 and centre the skin on x/z.
skin = np.concatenate([p for p, _, _ in groups["body"]])
lo, hi = skin.min(0), skin.max(0)
shift = np.array([-(lo[0] + hi[0]) / 2, -lo[1], -(lo[2] + hi[2]) / 2])
print("skin bbox (m):", np.round(lo, 3), np.round(hi, 3), "height", round(hi[1] - lo[1], 3))

gltf = {"asset": {"version": "2.0", "generator": f"bodyprot build_body.py (HRA united {SEX})"}, "scenes": [{"nodes": []}], "scene": 0,
        "nodes": [], "meshes": [], "accessors": [], "bufferViews": [], "buffers": [], "materials": []}
blob = bytearray()


def view(data: bytes, target: int) -> int:
    while len(blob) % 4:
        blob.append(0)
    off = len(blob)
    blob.extend(data)
    gltf["bufferViews"].append({"buffer": 0, "byteOffset": off, "byteLength": len(data), "target": target})
    return len(gltf["bufferViews"]) - 1


bounds = {}
for gid, parts in groups.items():
    if not parts:
        if gid not in ("uterus", "ovary", "breast", "prostate"):
            print("WARNING: no meshes for", gid)
        continue
    pos, nor, idx, base = [], [], [], 0
    for pp, _nn, ii in parts:
        pos.append(pp + shift)
        idx.append(ii + base)
        base += len(pp)
    V = np.concatenate(pos).astype(np.float32)
    I = np.concatenate(idx).astype(np.uint32)
    bounds[gid] = (V.min(0), V.max(0))
    pa = len(gltf["accessors"])
    gltf["accessors"] += [
        {"bufferView": view(V.tobytes(), 34962), "componentType": 5126, "count": len(V), "type": "VEC3", "min": V.min(0).tolist(), "max": V.max(0).tolist()},
        {"bufferView": view(I.tobytes(), 34963), "componentType": 5125, "count": len(I), "type": "SCALAR"},
    ]
    gltf["materials"].append({"name": gid, "pbrMetallicRoughness": {"baseColorFactor": [0.8, 0.8, 0.8, 1], "metallicFactor": 0, "roughnessFactor": 0.6}})
    gltf["meshes"].append({"name": gid, "primitives": [{"attributes": {"POSITION": pa}, "indices": pa + 1, "material": len(gltf["materials"]) - 1}]})
    gltf["nodes"].append({"name": gid, "mesh": len(gltf["meshes"]) - 1})
    gltf["scenes"][0]["nodes"].append(len(gltf["nodes"]) - 1)
    print(f"{gid:12s} {len(picked[gid]):4d} meshes {len(I)//3:9d} tris  bbox {np.round(V.min(0),3)} {np.round(V.max(0),3)}")

gltf["buffers"].append({"byteLength": len(blob)})
js = json.dumps(gltf, separators=(",", ":")).encode()
while len(js) % 4:
    js += b" "
while len(blob) % 4:
    blob.append(0)
with open(out, "wb") as f:
    f.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(blob)))
    f.write(struct.pack("<II", len(js), 0x4E4F534A))
    f.write(js)
    f.write(struct.pack("<II", len(blob), 0x004E4942))
    f.write(blob)

# marker suggestions for organs without meshes
if "kidney" in bounds:
    kl = [g for g in groups["kidney"]]
    (klo, khi) = bounds["kidney"]
    cz = (klo[2] + khi[2]) / 2
    print("adrenal markers ~", [[round(float(klo[0]) + 0.035, 3), round(float(khi[1]) + 0.01, 3), round(float(cz), 3)],
                                 [round(float(khi[0]) - 0.035, 3), round(float(khi[1]) + 0.01, 3), round(float(cz), 3)]])
segs = {}
for ni, n in enumerate(nodes):
    m = re.match(rf"{P}_(\w+?)_thoracic_spinal_cord_segment$", n.get("name", ""))
    if m and "mesh" in n:
        pts = np.concatenate([p for p, _, _ in mesh_arrays(ni)]) + shift
        segs[m.group(1)] = pts.mean(0)
if "prostate" in bounds:
    plo, phi = bounds["prostate"]
    cx = float(plo[0] + phi[0]) / 2
    ty, tz = float(plo[1]) - 0.075, float(phi[2]) + 0.035
    print("testis markers ~", [[round(cx - 0.028, 3), round(ty, 3), round(tz, 3)], [round(cx + 0.028, 3), round(ty, 3), round(tz, 3)]])
for s in ("fourth", "eighth", "twelfth"):
    if s in segs:
        c = segs[s]
        print(f"DRG {s}:", [round(float(c[0]) - 0.032, 3), round(float(c[1]), 3), round(float(c[2]) - 0.01, 3)],
              [round(float(c[0]) + 0.032, 3), round(float(c[1]), 3), round(float(c[2]) - 0.01, 3)])
print("wrote", out)
