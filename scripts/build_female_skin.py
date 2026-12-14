"""Build frontend/public/models/body_female_skin.glb, the female's outer body, from Blender Studio's
Human Base Meshes bundle (CC0): https://download.blender.org/demo/asset-bundles/human-base-meshes/
human-base-meshes-bundle-v1.4.1.zip

Run with Blender 4.2+ (a portable build is fine), then compress like the HRA bodies:
    blender -b human_base_meshes_bundle.blend --python scripts/build_female_skin.py -- 2 skin.glb
    npx @gltf-transform/cli weld skin.glb w.glb
    npx @gltf-transform/cli simplify w.glb s.glb --ratio 0.4 --error 0.0004
    npx @gltf-transform/cli meshopt s.glb frontend/public/models/body_female_skin.glb --level medium

Takes 'GEO-body_female_realistic' at the given multires level, removes vertices of the head that no
ray can see (the mouth cavity, which glows through the hologram shader), joins the eyeballs, and
scales and moves her to the HRA female frame: height 1.666 m, feet on y = 0, centred on x, head
centred at z = 0.003 (glTF axes, face toward +z). The organ fit table in bodyShape.ts was measured
against this output.
"""
import bpy, sys, bmesh, math, random
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree
argv = sys.argv[sys.argv.index("--")+1:]
lvl, out = int(argv[0]), argv[1]
src = bpy.data.objects['GEO-body_female_realistic']
eyes = [o for o in bpy.data.objects if o.parent is src and o.type == 'MESH']
for m in src.modifiers:
    if m.type == 'MULTIRES': m.levels = lvl
dg = bpy.context.evaluated_depsgraph_get()
me = bpy.data.meshes.new_from_object(src.evaluated_get(dg), depsgraph=dg)
me.transform(src.matrix_world)
bm = bmesh.new(); bm.from_mesh(me)
bvh = BVHTree.FromBMesh(bm)
zs = [v.co.z for v in bm.verts]; zmin, zmax = min(zs), max(zs)
random.seed(1)
dirs = []
for i in range(48):
    v = Vector((random.gauss(0,1), random.gauss(0,1), random.gauss(0,1))).normalized(); dirs.append(v)
dele = []
for v in bm.verts:
    if (v.co.z - zmin)/(zmax-zmin) < 0.84: continue
    blocked = 0
    for d in dirs:
        hit = bvh.ray_cast(v.co + d*0.002, d, 1.0)
        if hit[0] is not None: blocked += 1
    if blocked >= 47: dele.append(v)
print("interior verts removed", len(dele))
bmesh.ops.delete(bm, geom=dele, context='VERTS')
# eyes
centers = []
for e in eyes:
    em = bpy.data.meshes.new_from_object(e.evaluated_get(dg), depsgraph=dg); em.transform(e.matrix_world)
    c = sum((v.co for v in em.vertices), Vector()) / len(em.vertices); centers.append(c)
    bm.from_mesh(em)
bm.to_mesh(me); bm.free()
xs = [v.co.x for v in me.vertices]; cx = (min(xs)+max(xs))/2
head = [v.co for v in me.vertices if (v.co.z-zmin)/(zmax-zmin) > 0.92]
hy = (min(p.y for p in head)+max(p.y for p in head))/2
k = 1.666/(zmax-zmin)
T = Matrix.Translation((0, -0.003, 0)) @ Matrix.Scale(k, 4) @ Matrix.Translation((-cx, -hy, -zmin))
me.transform(T)
for c in centers:
    c2 = T @ c; print("eye three-coords", round(c2.x,4), round(c2.z,4), round(-c2.y,4))
for o in list(bpy.data.objects): bpy.data.objects.remove(o, do_unlink=True)
ob = bpy.data.objects.new("body", me); bpy.context.scene.collection.objects.link(ob)
bpy.ops.export_scene.gltf(filepath=out, export_format='GLB', export_normals=False, export_texcoords=False, export_materials='NONE', export_yup=True)
