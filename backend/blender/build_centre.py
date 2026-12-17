"""Build the Test Data Centre and the Project Alpha site map as an editable Blender scene.

The dashboard's "Open in Blender" button runs (POST /api/centre/blender/open):
    blender --factory-startup --python build_centre.py -- scene.json OUT_DIR --gui
and the offline build (tests, POST /api/centre/blender) runs the same with --background and without --gui.

scene.json comes from amber_site.centre.scene_spec. The four floors are laid out side by side so nothing hides
another, with the site map beside them. Every object is named by its tag or room and carries its flags; in the GUI the
sidebar (N) > Tool tab shows an "Amber flags" panel for the object you click. Writes OUT_DIR/centre.blend and, in the
background build, OUT_DIR/preview.png. Plain bpy, no add-ons.
"""

import json
import math
import sys
import textwrap
import urllib.request
from pathlib import Path

import bpy
from mathutils import Vector

GAP = 10.0  # metres between floors laid side by side
COLOURS = {
    "floor": (0.82, 0.82, 0.80, 1), "wall": (0.93, 0.92, 0.89, 1), "corridor": (0.70, 0.72, 0.74, 1),
    "text": (0.10, 0.10, 0.10, 1), "ideal": (0.30, 0.45, 0.62, 1), "rack": (0.16, 0.18, 0.22, 1),
    "matches": (0.24, 0.60, 0.36, 1), "moved": (0.90, 0.56, 0.12, 1), "issue": (0.80, 0.18, 0.16, 1),
    "not_installed": (0.60, 0.60, 0.60, 1), "unchecked": (0.45, 0.55, 0.70, 1),
    "power": (0.90, 0.20, 0.15, 1), "data": (0.20, 0.50, 0.95, 1), "water": (0.10, 0.70, 0.80, 1),
    "sprinkler": (0.95, 0.30, 0.60, 1), "drainage": (0.45, 0.32, 0.20, 1),
    "zone": (0.88, 0.86, 0.80, 1), "conflict": (0.80, 0.18, 0.16, 1), "needs_review": (0.90, 0.56, 0.12, 1),
    "info": (0.30, 0.45, 0.62, 1), "decided": (0.30, 0.45, 0.62, 1), "as_drawn": (0.55, 0.53, 0.50, 1),
}
FACES = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]


def material(name):
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
        mat.diffuse_color = COLOURS.get(name, COLOURS["ideal"])
    return mat


def collection(name, parent):
    col = bpy.data.collections.new(name)
    parent.children.link(col)
    return col


def tag(obj, title, flags):
    """What the Amber flags panel shows for this object."""
    obj["amber_title"] = title
    obj["amber_flags"] = "\n".join(flags)
    return obj


def box(name, col, centre, size, mat, rot_z=0.0):
    """A box mesh centred on `centre`, size (x, y, z) in metres. Built from data, not bpy.ops (fast)."""
    sx, sy, sz = (v / 2 for v in size)
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(x, y, z) for x in (-sx, sx) for y in (-sy, sy) for z in (-sz, sz)], [], FACES)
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
        faces += [tuple(base + i for i in f) for f in FACES]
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
    curve.materials.append(material(mat))
    obj = bpy.data.objects.new(name, curve)
    col.objects.link(obj)
    return obj


def label(name, col, text, at, size):
    curve = bpy.data.curves.new(name, type="FONT")
    curve.body = text
    curve.size = size
    curve.align_x = "CENTER"
    curve.materials.append(material("text"))
    obj = bpy.data.objects.new(name, curve)
    obj.location = at
    obj.hide_select = True
    col.objects.link(obj)
    return obj


def build_centre(spec, root):
    wall_h = spec["wall_height"]
    top = collection("Test Data Centre", root)
    for i, floor in enumerate(spec["floors"]):
        lv, ox = floor["id"], i * (spec["width"] + GAP)

        def at(x, y, z=0.0):  # plan (y down) to Blender (y up), floors side by side
            return (ox + x, -y, z)

        fcol = collection(f"{lv} {floor['name']}", top)
        structure, equipment = collection(f"{lv} Structure", fcol), collection(f"{lv} Equipment", fcol)
        services = {}
        label(f"{lv} title", fcol, f"{lv}  {floor['name']}", at(spec["width"] / 2, -3, 0), 2.2)
        for room in (r for r in spec["rooms"] if r["level"] == lv):
            (x0, y0), _, (x1, y1), _ = room["polygon"]
            slab = box(f"{room['id']} {room['name']}", structure, at((x0 + x1) / 2, (y0 + y1) / 2, -0.05),
                       (x1 - x0, y1 - y0, 0.1), "corridor" if room["kind"] == "corridor" else "floor")
            tag(slab, f"{room['name']} ({room['id']})", room["flags"])
            label(f"{room['id']} label", structure, room["name"], at((x0 + x1) / 2, (y0 + y1) / 2, 0.02), 0.7)
        for k, ((ax, ay), (bx, by)) in enumerate(spec["walls"][lv]):
            length = math.hypot(bx - ax, by - ay)
            if length > 0.01:
                box(f"{lv} Wall {k + 1:02d}", structure, at((ax + bx) / 2, (ay + by) / 2, wall_h / 2),
                    (length, 0.2, wall_h), "wall", rot_z=-math.atan2(by - ay, bx - ax)).hide_select = True
        for e in (e for e in spec["equipment"] if e["level"] == lv):
            w, d, h = e["size"]
            pos = e["ideal"] if spec["mode"] == "ideal" else e["current"]
            mat = ("rack" if e["category"] == "rack" else "ideal") if spec["mode"] == "ideal" else e["diff"]
            if pos:
                tag(box(e["tag"], equipment, at(pos[0], pos[1], h / 2), (w, d, h), mat), e["tag"], e["flags"])
            if spec["mode"] == "current" and e["diff"] != "matches":  # where the plan wants it, as a wireframe
                ghost = box(f"{e['tag']} (Ideal)", equipment, at(e["ideal"][0], e["ideal"][1], h / 2), (w, d, h), e["diff"])
                ghost.display_type = "WIRE"
                ghost.hide_render = True
                tag(ghost, f"{e['tag']} (where the plan wants it)", e["flags"])
        for s in (s for s in spec["services"] if s["level"] == lv):
            if s["kind"] not in services:
                services[s["kind"]] = collection(f"{lv} Hidden services: {s['kind']}", fcol)
            pts = [at(x, y, z) for x, y, z in s["points"]]
            obj = (points_mesh(s["id"], services[s["kind"]], pts, 0.08, "sprinkler") if s.get("heads")
                   else tube(s["id"], services[s["kind"]], pts, 0.06, s["kind"]))
            tag(obj, f"{s['kind']} run {s['id']}", s["flags"])
            obj.hide_select = bool(s.get("heads"))  # a ceiling-wide grid of heads would catch every click


def build_site_map(site, root, y_offset):
    """Project Alpha's site map (zones, equipment and their open flags), laid out flat below the building."""
    col = collection(f"Site map: {site['name']}", root)

    def at(x, y, z=0.0):
        return (x, -(y + y_offset), z)

    label("Site map title", col, f"Site map: {site['name']}", at(site["width"] / 2, -3, 0), 2.2)
    for z in site["zones"]:
        xs, ys = [p[0] for p in z["polygon"]], [p[1] for p in z["polygon"]]
        mesh = bpy.data.meshes.new(z["name"])
        mesh.from_pydata([at(x, y, -0.02) for x, y in z["polygon"]], [], [tuple(range(len(z["polygon"])))])
        mesh.materials.append(material("zone"))
        obj = bpy.data.objects.new(f"{z['code']} {z['name']}", mesh)
        col.objects.link(obj)
        tag(obj, f"{z['name']} ({z['code']})", z["flags"])
        for k, (a, b) in enumerate(zip(z["polygon"], z["polygon"][1:] + z["polygon"][:1])):  # low kerb on each edge
            length = math.hypot(b[0] - a[0], b[1] - a[1])
            if length > 0.01:
                box(f"{z['code']} edge {k + 1}", col, at((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, 0.15), (length, 0.12, 0.3),
                    "wall", rot_z=-math.atan2(b[1] - a[1], b[0] - a[0])).hide_select = True
        label(f"{z['code']} label", col, z["name"], at(sum(xs) / len(xs), sum(ys) / len(ys), 0.01), 0.6)
    for e in site["elements"]:
        if e["x"] is None:
            continue
        obj = box(e["tag"], col, at(e["x"], e["y"], 0.6), (0.9, 0.9, 1.2), e["status"])
        tag(obj, e["tag"], e["flags"])
        label(f"{e['tag']} label", col, e["tag"], at(e["x"], e["y"] - 0.9, 1.3), 0.45)
        if e.get("drawn"):  # Ideal before the decision moved it
            ghost = box(f"{e['tag']} (as first drawn)", col, at(e["drawn"][0], e["drawn"][1], 0.6), (0.9, 0.9, 1.2), "as_drawn")
            ghost.display_type = "WIRE"
            tag(ghost, f"{e['tag']} (as first drawn)", e["flags"])
    for g in site.get("seen", []):  # Current: a unit an install check saw where the plan doesn't put it
        tag(box(g["name"], col, at(g["x"], g["y"], 0.5), (0.8, 0.8, 1.0), "moved"), g["name"], [f for f in g["flags"] if f])


def build(spec):
    for obj in list(bpy.data.objects):  # the factory scene's cube, camera and light
        bpy.data.objects.remove(obj)
    for col in list(bpy.data.collections):  # and its empty "Collection"
        bpy.data.collections.remove(col)
    root = bpy.context.scene.collection
    build_centre(spec, root)
    if spec.get("site_map"):
        build_site_map(spec["site_map"], root, spec["depth"] + 12)


# ------------------------------------------------------------------ click an object, see its flags

class AmberFlags:
    """Draws the clicked object's flags. Shown on both the Tool and Item tabs of the sidebar (N)."""
    bl_label = "Amber flags"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_order = 0

    def draw(self, context):
        obj, layout = context.active_object, self.layout
        if obj is None or "amber_title" not in obj:
            layout.label(text="Click an equipment item, room or service run.")
            return
        layout.label(text=obj["amber_title"], icon="INFO")
        width = max(24, int(context.region.width / 9.5))  # characters that fit: the sidebar doesn't wrap text
        for line in (obj["amber_flags"] or "No flags recorded.").splitlines():
            icon = "ERROR" if line.startswith(("Issue", "Open")) else "DOT"
            for k, part in enumerate(textwrap.wrap(line, width) or [""]):
                layout.label(text=part, icon=icon if k == 0 else "BLANK1")


class AMBER_PT_flags(AmberFlags, bpy.types.Panel):
    bl_category = "Tool"


class AMBER_PT_flags_item(AmberFlags, bpy.types.Panel):
    bl_category = "Item"


def show_ui():
    """Open the sidebar (the Amber flags panel is at the top of its Tool tab) and frame the whole model."""
    objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    lo = Vector((min(o.location.x for o in objs), min(o.location.y for o in objs), 0))
    hi = Vector((max(o.location.x for o in objs), max(o.location.y for o in objs), 4))
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type != "VIEW_3D":
                continue
            space = area.spaces.active
            space.show_region_ui = True
            space.shading.type = "SOLID"
            space.shading.color_type = "MATERIAL"
            space.clip_end = 5000
            space.region_3d.view_location = (lo + hi) / 2
            space.region_3d.view_distance = max(hi.x - lo.x, hi.y - lo.y) * 1.05
            area.tag_redraw()
    return None  # run once


_last_focus = {"seq": None}


def follow_dashboard(server, seen):
    """Every second, ask the server which unit the dashboard has open, and select and frame it here."""
    _last_focus["seq"] = seen  # only what the dashboard opens after Blender started

    def poll():
        try:
            with urllib.request.urlopen(f"{server}/api/centre/blender/focus", timeout=0.3) as r:
                focus = json.loads(r.read())
        except Exception:
            return 2.0  # server away: try again later
        if focus["seq"] == _last_focus["seq"]:
            return 1.0
        _last_focus["seq"] = focus["seq"]
        obj = bpy.data.objects.get(focus.get("tag") or "")
        if obj is None:
            return 1.0
        for o in bpy.context.view_layer.objects.selected:
            o.select_set(False)
        obj.hide_set(False)
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == "VIEW_3D":
                    area.spaces.active.region_3d.view_location = obj.location
                    area.spaces.active.region_3d.view_distance = 25
                    area.tag_redraw()
        return 1.0
    bpy.app.timers.register(poll, first_interval=1.0, persistent=True)


def preview(out_png):
    scene = bpy.context.scene
    objs = [o for o in scene.objects if o.type == "MESH"]
    lo = Vector((min(o.location.x for o in objs), min(o.location.y for o in objs), 0))
    hi = Vector((max(o.location.x for o in objs), max(o.location.y for o in objs), 5))
    centre = (lo + hi) / 2
    cam = bpy.data.objects.new("Preview camera", bpy.data.cameras.new("Preview camera"))
    scene.collection.objects.link(cam)
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = max(hi.x - lo.x, hi.y - lo.y) * 1.1
    cam.data.clip_end = 2000
    cam.location = centre + Vector((-60, -80, 90))
    cam.rotation_euler = (centre - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = cam
    scene.world = bpy.data.worlds.new("Background")
    scene.world.color = (0.93, 0.93, 0.91)
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "MATERIAL"
    scene.render.resolution_x, scene.render.resolution_y = 1600, 900
    scene.render.filepath = str(out_png)
    bpy.ops.render.render(write_still=True)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    spec = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    out, gui = Path(argv[1]), "--gui" in argv
    build(spec)
    bpy.ops.wm.save_as_mainfile(filepath=str(out / "centre.blend"))
    if gui:
        bpy.utils.register_class(AMBER_PT_flags)
        bpy.utils.register_class(AMBER_PT_flags_item)
        bpy.app.timers.register(show_ui, first_interval=1.0)
        if spec.get("server"):
            follow_dashboard(spec["server"], spec.get("focus_seq", 0))
    else:
        try:
            preview(out / "preview.png")
        except Exception as exc:  # the model is still saved
            print(f"preview failed: {exc}")
    print(f"built {spec['mode']} model: {len(bpy.data.objects)} objects")


if __name__ == "__main__":
    main()
