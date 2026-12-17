"""Build the Test Data Centre as an editable Blender scene.

Run by the dashboard (POST /api/centre/blender) as:
    blender --background --factory-startup --python build_centre.py -- scene.json OUT_DIR

scene.json comes from amber_site.centre.scene_spec: one state (ideal or current), the chosen floors and service layers.
Writes OUT_DIR/centre.blend (one collection per floor, with Structure, Equipment and one collection per service kind,
every object named by its tag or room) and OUT_DIR/preview.png (a Workbench render). Plain bpy, no add-ons.
"""

import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

COLOURS = {
    "floor": (0.82, 0.82, 0.80, 1), "wall": (0.92, 0.91, 0.88, 1), "corridor": (0.70, 0.72, 0.74, 1),
    "rack": (0.16, 0.18, 0.22, 1), "equipment": (0.30, 0.45, 0.62, 1),
    "matches": (0.24, 0.60, 0.36, 1), "moved": (0.90, 0.56, 0.12, 1), "issue": (0.80, 0.18, 0.16, 1),
    "not_installed": (0.60, 0.60, 0.60, 1), "unchecked": (0.45, 0.55, 0.70, 1),
    "power": (0.90, 0.20, 0.15, 1), "data": (0.20, 0.50, 0.95, 1), "water": (0.10, 0.70, 0.80, 1),
    "sprinkler": (0.95, 0.30, 0.60, 1), "drainage": (0.45, 0.32, 0.20, 1),
}


def material(name):
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
        mat.diffuse_color = COLOURS[name]
        mat.use_nodes = True
        mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = COLOURS[name]
    return mat


def collection(name, parent):
    col = bpy.data.collections.new(name)
    parent.children.link(col)
    return col


def box(name, col, centre, size, mat, rot_z=0.0):
    """A box mesh with its origin at its centre, size (x, y, z) in metres. Built from data, not bpy.ops (fast)."""
    sx, sy, sz = (v / 2 for v in size)
    verts = [(x, y, z) for x in (-sx, sx) for y in (-sy, sy) for z in (-sz, sz)]
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.materials.append(material(mat))
    obj = bpy.data.objects.new(name, mesh)
    obj.location = centre
    obj.rotation_euler[2] = rot_z
    col.objects.link(obj)
    return obj


def points_mesh(name, col, points, half, mat):
    """Many small boxes (sprinkler heads) as one mesh object."""
    verts, faces = [], []
    for cx, cy, cz in points:
        base = len(verts)
        verts += [(cx + x, cy + y, cz + z) for x in (-half, half) for y in (-half, half) for z in (-half / 2, half / 2)]
        faces += [tuple(base + i for i in f) for f in
                  [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.materials.append(material(mat))
    obj = bpy.data.objects.new(name, mesh)
    col.objects.link(obj)
    return obj


def tube(name, col, points, radius, mat):
    """A polyline as a curve with a round bevel, so it stays editable as a path."""
    curve = bpy.data.curves.new(name, type="CURVE")
    curve.dimensions = "3D"
    curve.bevel_depth = radius
    spline = curve.splines.new("POLY")
    spline.points.add(len(points) - 1)
    for p, (x, y, z) in zip(spline.points, points):
        p.co = (x, y, z, 1)
    obj = bpy.data.objects.new(name, curve)
    obj.data.materials.append(material(mat))
    col.objects.link(obj)
    return obj


def plan(x, y, z):
    """Plan frame (y down) to Blender (y up)."""
    return (x, -y, z)


def build(spec):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    root = bpy.context.scene.collection
    wall_h = spec["wall_height"]
    for floor in spec["floors"]:
        lv, z0 = floor["id"], floor["elevation"]
        fcol = collection(f"{lv} {floor['name']}", root)
        structure, equipment = collection(f"{lv} Structure", fcol), collection(f"{lv} Equipment", fcol)
        services = {}
        for room in (r for r in spec["rooms"] if r["level"] == lv):
            (x0, y0), _, (x1, y1), _ = room["polygon"]
            box(f"{room['id']} {room['name']}", structure, plan((x0 + x1) / 2, (y0 + y1) / 2, z0 - 0.05),
                (x1 - x0, y1 - y0, 0.1), "corridor" if room["kind"] == "corridor" else "floor")
        for i, ((ax, ay), (bx, by)) in enumerate(spec["walls"][lv]):
            length = math.hypot(bx - ax, by - ay)
            if length < 0.01:
                continue
            box(f"{lv} Wall {i + 1:02d}", structure, plan((ax + bx) / 2, (ay + by) / 2, z0 + wall_h / 2),
                (length, 0.2, wall_h), "wall", rot_z=-math.atan2(by - ay, bx - ax))
        for e in (e for e in spec["equipment"] if e["level"] == lv):
            w, d, h = e["size"]
            mat = e["diff"] if spec["mode"] == "current" else ("rack" if e["category"] == "rack" else "equipment")
            obj = box(e["tag"], equipment, plan(e["position"][0], e["position"][1], z0 + h / 2), (w, d, h), mat)
            obj["category"], obj["state"] = e["category"], e["diff"]
        for s in (s for s in spec["services"] if s["level"] == lv):
            if s["kind"] not in services:
                services[s["kind"]] = collection(f"{lv} Services: {s['kind']}", fcol)
            pts = [plan(x, y, z0 + z) for x, y, z in s["points"]]
            if s.get("heads"):
                points_mesh(s["id"], services[s["kind"]], pts, 0.08, "sprinkler")
            else:
                tube(s["id"], services[s["kind"]], pts, 0.06, s["kind"])
    return root


def preview(out_png):
    scene = bpy.context.scene
    objs = [o for o in scene.objects if o.type in ("MESH", "CURVE")]
    lo = Vector((min(o.location.x for o in objs) - 5, min(o.location.y for o in objs) - 5, 0))
    hi = Vector((max(o.location.x for o in objs) + 5, max(o.location.y for o in objs) + 5,
                 max(o.location.z for o in objs) + 5))
    centre = (lo + hi) / 2
    cam = bpy.data.objects.new("Preview camera", bpy.data.cameras.new("Preview camera"))
    scene.collection.objects.link(cam)
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = max(hi.x - lo.x, hi.y - lo.y, hi.z * 2) * 1.25
    cam.location = centre + Vector((-45, -60, 55))
    cam.rotation_euler = (centre - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = cam
    scene.world = bpy.data.worlds.new("Background")
    scene.world.color = (0.93, 0.93, 0.91)
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "MATERIAL"
    scene.display.shading.show_shadows = True
    scene.render.resolution_x, scene.render.resolution_y = 1280, 800
    scene.render.filepath = str(out_png)
    bpy.ops.render.render(write_still=True)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    spec = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    out = Path(argv[1])
    build(spec)
    bpy.ops.wm.save_as_mainfile(filepath=str(out / "centre.blend"))
    try:
        preview(out / "preview.png")
    except Exception as exc:  # the model is still saved; the dashboard says the preview is missing
        print(f"preview failed: {exc}")
    bpy.ops.wm.save_as_mainfile(filepath=str(out / "centre.blend"))
    print(f"built {spec['mode']} model: {len(bpy.data.objects)} objects")


if __name__ == "__main__":
    main()
