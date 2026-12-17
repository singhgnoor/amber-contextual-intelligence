"""Build one project's site map in Blender as a copy of the dashboard's 3D view (src/sitemap/static/view3d.js).

Run by POST /api/centre/blender/open:
    blender --factory-startup --python build_map.py -- job.json OUT.blend [--gui]

job.json = {"project", "theme": "light" | "dark", "map": <the IdealMap the 3D view shows>, "server": <dashboard URL>}.
The same records and the same rules as view3d.js: a slab per zone in its kind's colour, translucent walls of
floor_height_m, one box per item coloured by its worst flag (critical / warning / ok), a halo under critical items,
labels, a 1 m / 5 m grid and the same camera angle. Colours are the CSS tokens of src/sitemap/static/style.css.
Click an object: the sidebar (N) shows its flags in the "Amber flags" panel. In the GUI it also follows the dashboard:
the equipment you open there is selected and framed here.
"""

import json
import math
import sys
import textwrap
import urllib.request
from pathlib import Path

import bpy
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(Path(__file__).resolve().parent))
import amber_review as review
sys.path.pop(0)

FIELD = {}
ANSWERS = {}
QUESTIONS = {}
SERVER = None
POOL = ThreadPoolExecutor(max_workers=1)

from mathutils import Vector

# style.css, :root (light) and the dark theme
PALETTES = {
    "light": {"bg": "#f4f2ee", "ink": "#1f1d1a", "muted": "#6d685f", "label_bg": "#ffffff", "grid": "#cfc9be",
              "edge": "#b9b2a5", "accent": "#c2571a", "crit": "#c0392b", "warn": "#b7791f", "ok": "#2f7d4f",
              "zone": {"room": "#e9e5dc", "corridor": "#f1eee8", "laydown": "#f1eee8", "exterior": "#f1eee8",
                       "other": "#f1eee8"}},
    "dark": {"bg": "#151412", "ink": "#ecebe7", "muted": "#a29d94", "label_bg": "#1e1c1a", "grid": "#3a3631",
             "edge": "#4a463f", "accent": "#e0783a", "crit": "#ef6a5a", "warn": "#e0a843", "ok": "#4fae75",
             "zone": {"room": "#24221f", "corridor": "#1c1a18", "laydown": "#1c1a18", "exterior": "#1c1a18",
                      "other": "#1c1a18"}},
}
# view3d.js SERVICE_COLORS: fixed, so a water pipe is blue in light and dark mode alike
SERVICE_COLOURS = {"water_pipe": "#2f7fd8", "sprinkler_pipe": "#d94141", "gas_pipe": "#e2b100",
                   "electrical_conduit": "#ef8a12", "data_conduit": "#8d62d9", "drain_pipe": "#7f8c99", "other": "#8a8580"}
VIEW_ANGLE = Vector((-0.72, -1.05, 0.99)).normalized()  # view3d.js ANGLE (-0.72, 0.99, 1.05), y-up to z-up


def srgb(hex_colour):
    """A CSS hex colour as linear RGB (what Blender's colour sockets expect)."""
    def lin(c):
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    h = hex_colour.lstrip("#")
    return tuple(lin(int(h[i:i + 2], 16) / 255) for i in (0, 2, 4))


def mix(a, b, t):
    """THREE.Color(a).lerp(b, t), done on linear values like three.js does."""
    return tuple(x + (y - x) * t for x, y in zip(srgb(a), srgb(b)))


_materials = {}


def material(kind, colour, opacity=1.0):
    """kind 'basic' = unlit (MeshBasicMaterial), 'standard' = lit, roughness 0.86 (MeshStandardMaterial)."""
    rgb = srgb(colour) if isinstance(colour, str) else colour
    key = (kind, tuple(round(c, 5) for c in rgb), opacity)
    if key in _materials:
        return _materials[key]
    mat = bpy.data.materials.new(f"{kind} {colour if isinstance(colour, str) else 'mix'} {opacity}")
    mat.diffuse_color = (*rgb, opacity)
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    if kind == "standard":
        shader = nodes.new("ShaderNodeBsdfPrincipled")
        shader.inputs["Base Color"].default_value = (*rgb, 1)
        shader.inputs["Roughness"].default_value = 0.86
    else:
        shader = nodes.new("ShaderNodeEmission")
        shader.inputs["Color"].default_value = (*rgb, 1)
    if opacity < 1:
        clear, mixer = nodes.new("ShaderNodeBsdfTransparent"), nodes.new("ShaderNodeMixShader")
        mixer.inputs["Fac"].default_value = opacity
        links.new(clear.outputs[0], mixer.inputs[1])
        links.new(shader.outputs[0], mixer.inputs[2])
        links.new(mixer.outputs[0], out.inputs["Surface"])
        for attr, value in (("surface_render_method", "BLENDED"), ("blend_method", "BLEND")):
            if hasattr(mat, attr):
                try:
                    setattr(mat, attr, value)
                except TypeError:
                    pass
        mat.use_backface_culling = False
    else:
        links.new(shader.outputs[0], out.inputs["Surface"])
    _materials[key] = mat
    return mat


def mesh_object(name, col, verts, faces, mat):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.materials.append(mat)
    obj = bpy.data.objects.new(name, mesh)
    col.objects.link(obj)
    return obj


def p(x, y, z=0.0):
    """Plan (x right, y down, metres) to Blender (z up)."""
    return (x, -y, z)


def strips(name, col, segments, width, mat, z=0.0):
    """Line segments drawn as thin flat strips (Blender can't colour plain edges per object)."""
    verts, faces = [], []
    for (x1, y1, z1), (x2, y2, z2) in segments:
        dx, dy = x2 - x1, y2 - y1
        n = math.hypot(dx, dy)
        if n < 1e-9:  # vertical line: a thin upright quad
            ox, oy = width / 2, 0.0
        else:
            ox, oy = -dy / n * width / 2, dx / n * width / 2
        b = len(verts)
        verts += [p(x1 + ox, y1 + oy, z1 + z), p(x1 - ox, y1 - oy, z1 + z), p(x2 - ox, y2 - oy, z2 + z), p(x2 + ox, y2 + oy, z2 + z)]
        if n < 1e-9:
            verts[-4:] = [p(x1 - width / 2, y1, z1), p(x1 + width / 2, y1, z1), p(x2 + width / 2, y2, z2), p(x2 - width / 2, y2, z2)]
        faces.append((b, b + 1, b + 2, b + 3))
    obj = mesh_object(name, col, verts, faces, mat)
    obj.hide_select = True
    return obj


def tag(obj, title, lines):
    obj["amber_title"] = title
    obj["amber_flags"] = "\n".join(lines)
    return obj


def label(name, col, text, at, size, colour, upright=False, plate=None):
    curve = bpy.data.curves.new(name, type="FONT")
    curve.body = text
    curve.size = size
    curve.align_x, curve.align_y = "CENTER", "CENTER"
    curve.materials.append(material("basic", colour))
    obj = bpy.data.objects.new(name, curve)
    obj.location = at
    if upright:
        obj.rotation_euler[0] = math.pi / 2
    obj.hide_select = True
    col.objects.link(obj)
    if plate:  # the label's background, like the 3D view's label sprites
        w, h = len(text) * size * 0.62 + size * 0.8, size * 1.45
        verts = [(-w / 2, -h / 2, -0.01), (w / 2, -h / 2, -0.01), (w / 2, h / 2, -0.01), (-w / 2, h / 2, -0.01)]
        back = mesh_object(f"{name} plate", col, verts, [(0, 1, 2, 3)], material("basic", plate, 0.92))
        back.parent = obj
        back.hide_select = True
    return obj


def centroid(poly):
    a = cx = cy = 0.0
    for i, (x1, y1) in enumerate(poly):
        x2, y2 = poly[(i + 1) % len(poly)]
        c = x1 * y2 - x2 * y1
        a, cx, cy = a + c, cx + (x1 + x2) * c, cy + (y1 + y2) * c
    a /= 2
    return poly[0] if abs(a) < 1e-9 else (cx / (6 * a), cy / (6 * a))


def worst(flags):
    fs = [f for f in flags if f["severity"] != "info"]
    return "crit" if any(f["severity"] == "critical" for f in fs) else ("warn" if fs else "ok")


def flag_lines(flags):
    order = {"critical": 0, "warning": 1, "info": 2}
    return [f"{f['severity'].capitalize()} {f['code']}: {f['message']}" for f in sorted(flags, key=lambda f: order[f["severity"]])]


def build(job):
    m, c = job["map"], PALETTES.get(job.get("theme"), PALETTES["light"])
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    for col in list(bpy.data.collections):
        bpy.data.collections.remove(col)
    scene, root = bpy.context.scene, bpy.context.scene.collection
    plan = m["plan"]
    width, depth, wall_h = plan["width_m"], plan["height_m"], plan.get("floor_height_m")
    u = max(width, depth) / 60
    by_subject = {}
    for key, record in FIELD.items():
        by_subject[key] = list(record["flags"])
    for f in m["flags"]:
        by_subject.setdefault(f["subject"], []).append(f)
        if f["subject"] in FIELD:
            FIELD[f["subject"]].setdefault("plan", []).append(f)
    top = bpy.data.collections.new(f"{m['project_name']} v{m['version']}")
    root.children.link(top)
    cols = {k: bpy.data.collections.new(k) for k in ("Grid", "Zones", "Walls", "Equipment", "Hidden services", "Labels")}
    for col in cols.values():
        top.children.link(col)

    # grid: a line every metre, darker every 5 m
    minor, major = [], []
    for x in range(int(width) + 1):
        (major if x % 5 == 0 else minor).append(((x, 0, 0), (x, depth, 0)))
    for y in range(int(depth) + 1):
        (major if y % 5 == 0 else minor).append(((0, y, 0), (width, y, 0)))
    strips("Grid 1 m", cols["Grid"], minor, u * 0.012, material("basic", c["grid"], 0.35 if job.get("theme") == "dark" else 0.45), u * 0.01)
    strips("Grid 5 m", cols["Grid"], major, u * 0.02, material("basic", c["grid"], 0.8 if job.get("theme") == "dark" else 0.9), u * 0.01)

    zone_names = {}
    for z in m["zones"]:
        poly, colour = z["polygon"], c["zone"].get(z["kind"], c["zone"]["other"])
        zone_names[z["id"]] = z["name"]
        t = u * 0.14
        n = len(poly)
        verts = [p(x, y, 0) for x, y in poly] + [p(x, y, -t) for x, y in poly]
        faces = [tuple(reversed(range(n))), tuple(range(n, 2 * n))] + [(i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n)]
        slab = mesh_object(f"{z['id']} {z['name']}", cols["Zones"], verts, faces, material("basic", colour))
        tag(slab, f"{z['name']} ({z['id']}, {z['kind']})", flag_lines(by_subject.get(z["id"], [])) or ["No flags on this zone."])
        slab["amber_key"] = z["id"]
        edges = [((x, y, 0), (*poly[(i + 1) % n], 0)) for i, (x, y) in enumerate(poly)]
        strips(f"{z['id']} outline", cols["Zones"], edges, u * 0.03, material("basic", c["edge"], 0.9), u * 0.02)
        if wall_h is not None:
            wverts, wfaces = [], []
            for i, (x, y) in enumerate(poly):
                nx, ny = poly[(i + 1) % n]
                b = len(wverts)
                wverts += [p(x, y, 0), p(nx, ny, 0), p(nx, ny, wall_h), p(x, y, wall_h)]
                wfaces.append((b, b + 1, b + 2, b + 3))
            walls = mesh_object(f"{z['id']} walls", cols["Walls"], wverts, wfaces,
                                material("basic", mix(colour, c["muted"], 0.55), 0.18))
            walls.hide_select = True
            wall_edges = []
            for i, (x, y) in enumerate(poly):
                nx, ny = poly[(i + 1) % n]
                wall_edges += [((x, y, 0), (x, y, wall_h)), ((x, y, wall_h), (nx, ny, wall_h))]
            strips(f"{z['id']} wall edges", cols["Walls"], wall_edges, u * 0.025, material("basic", c["edge"], 0.6))
        cx, cy = centroid(poly)
        label(f"{z['id']} label", cols["Labels"], z["name"], p(cx, cy, u * 0.05), u * 0.55, c["muted"], plate=c["label_bg"])

    for it in m["items"]:
        flags = by_subject.get(it["tag"], [])
        sev = worst(flags)
        colour = c[sev]
        x, y = it["position"]
        fp, h = it.get("footprint_m"), it.get("height_m")
        if fp and h is not None:
            w, d = fp
            verts = [p(x + sx * w / 2, y + sy * d / 2, sz) for sx in (-1, 1) for sy in (-1, 1) for sz in (0, h)]
            box = mesh_object(it["tag"], cols["Equipment"], verts,
                              [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)],
                              material("standard", colour))
            top_z, radius = h, max(math.hypot(w, d) / 2, u * 0.62)
        else:  # no dimensions: a diamond, as in the 3D view
            r = u * 0.39
            cz = u * 0.45
            verts = [p(x + r, y, cz), p(x - r, y, cz), p(x, y + r, cz), p(x, y - r, cz), p(x, y, cz + r), p(x, y, cz - r)]
            box = mesh_object(it["tag"], cols["Equipment"], verts,
                              [(0, 2, 4), (2, 1, 4), (1, 3, 4), (3, 0, 4), (2, 0, 5), (1, 2, 5), (3, 1, 5), (0, 3, 5)],
                              material("standard", colour))
            top_z, radius = u * 0.84, u * 0.62
        if it.get("rotation_deg"):  # rotate about the item's own centre, clockwise in plan
            for v in box.data.vertices:
                dx, dy = v.co.x - x, v.co.y + y
                a = -math.radians(it["rotation_deg"])
                v.co.x, v.co.y = x + dx * math.cos(a) - dy * math.sin(a), -y + dx * math.sin(a) + dy * math.cos(a)
        po = it.get("po") or {}
        info = [f"{it['description']} ({it['category']}) in {zone_names.get(it['zone_id'], it['zone_id'])}",
                f"Status: {'critical flag' if sev == 'crit' else 'warning' if sev == 'warn' else 'no open issues'}"]
        if po:
            info.append(f"Ordered: {po['po_id']} line {po['line']}, {po['manufacturer']} {po['model']}")
        if it.get("need_by"):
            info.append(f"Needed by {it['need_by']}")
        if it["tag"] in FIELD:
            info[1] = "Field status: " + FIELD[it["tag"]]["state"].replace("_", " ")
        tag(box, it["tag"], info + flag_lines(flags))
        box["amber_key"] = it["tag"]
        if sev == "crit":  # the red halo the 3D view draws under critical items
            ring, segs = [], 48
            for k in range(segs):
                a1, a2 = 2 * math.pi * k / segs, 2 * math.pi * (k + 1) / segs
                ring.append(((x + radius * math.cos(a1), y + radius * math.sin(a1), 0), (x + radius * math.cos(a2), y + radius * math.sin(a2), 0)))
            strips(f"{it['tag']} halo", cols["Equipment"], ring, u * 0.13, material("basic", colour, 0.62), u * 0.055)
        badge = f"  ! {len(flags)}" if flags and FIELD else ""
        marker = label(f"{it['tag']} label", cols["Labels"], it["tag"] + badge + (" *" if it.get("geometry_assumed") else ""),
              p(x, y, top_z + u * 0.23 + u * 0.16), u * 0.32, "#ffffff" if badge else c["ink"], upright=True, plate=colour if badge else c["label_bg"])
        if FIELD:
            for obj in [marker, *marker.children]:
                obj.hide_select = False
                obj["amber_key"] = it["tag"]
                tag(obj, it["tag"], box["amber_flags"].splitlines())

    # recorded hidden services (pipes and conduits in the walls), as tubes of their diameter
    for svc in job.get("services", []):
        colour = SERVICE_COLOURS.get(svc["kind"], SERVICE_COLOURS["other"])
        radius = max((svc.get("diameter_mm") or 25) / 2000, u * 0.07)
        curve = bpy.data.curves.new(svc["id"], type="CURVE")
        curve.dimensions, curve.bevel_depth, curve.bevel_resolution = "3D", radius, 3
        spline = curve.splines.new("POLY")
        spline.points.add(len(svc["path"]) - 1)
        for pt, (x, y, z) in zip(spline.points, svc["path"]):
            pt.co = (*p(x, y, z), 1)
        mat = material("standard", colour)
        curve.materials.append(mat)
        obj = bpy.data.objects.new(svc["id"], curve)
        cols["Hidden services"].objects.link(obj)
        name = f"{svc.get('kind_label', svc['kind'])}{' Ø' + str(int(svc['diameter_mm'])) if svc.get('diameter_mm') else ''}"
        tag(obj, name, [s for s in (svc.get("label"), svc.get("carries") and f"Carries {svc['carries']}",
                                     svc.get("criticality") and f"Criticality: {svc['criticality']}", svc.get("note")) if s])
        xs, ys, zs = zip(*svc["path"])
        label(f"{svc['id']} label", cols["Labels"], name, p(sum(xs) / len(xs), sum(ys) / len(ys), max(zs) + u * 0.35),
              u * 0.3, colour, upright=True, plate=c["label_bg"])

    # scale bar, as in the 3D view
    bar, sy = (5 if width >= 30 else 1), depth + u * 1.5
    strips("Scale bar", cols["Labels"], [((0, sy, 0), (bar, sy, 0))], u * 0.05, material("basic", c["ink"]))
    label("Scale label", cols["Labels"], f"{bar} m", p(bar / 2, sy + u * 0.9, u * 0.1), u * 0.3, c["ink"])

    # background and light: the 3D view's background colour, a hemisphere-like ambient and one sun
    world = bpy.data.worlds.new("Scene background")
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    bg_cam, bg_light = nt.nodes.new("ShaderNodeBackground"), nt.nodes.new("ShaderNodeBackground")
    bg_cam.inputs["Color"].default_value = (*srgb(c["bg"]), 1)
    bg_light.inputs["Color"].default_value = (*srgb("#d8d2c8"), 1)
    is_cam, mixer, out = nt.nodes.new("ShaderNodeLightPath"), nt.nodes.new("ShaderNodeMixShader"), nt.nodes.new("ShaderNodeOutputWorld")
    nt.links.new(is_cam.outputs["Is Camera Ray"], mixer.inputs["Fac"])
    nt.links.new(bg_light.outputs[0], mixer.inputs[1])
    nt.links.new(bg_cam.outputs[0], mixer.inputs[2])
    nt.links.new(mixer.outputs[0], out.inputs["Surface"])
    scene.world = world
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", type="SUN"))
    sun.data.energy = 2.0
    sun.rotation_euler = Vector((-10, -15, 30)).to_track_quat("Z", "Y").to_euler()  # three.js light at (-10, 30, 15)
    sun.hide_select = True
    root.objects.link(sun)
    for engine in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
        try:
            scene.render.engine = engine
            break
        except TypeError:
            continue
    scene.view_settings.view_transform = "Standard"  # colours as the browser shows them, no filmic curve
    scene["amber_project"] = job["project"]
    return {"centre": Vector((width / 2, -depth / 2, 0)), "size": max(width, depth)}


# ------------------------------------------------------------------ click an object, see its flags

class AMBER_OT_ask(bpy.types.Operator):
    bl_idname = "amber.ask"
    bl_label = "Ask Amber to resolve"
    bl_description = "Review this item against the site records. No automatic approvals or repairs"

    def execute(self, context):
        if not context.active_object:
            return {"CANCELLED"}
        key = context.active_object.get("amber_key")
        if key not in FIELD or ANSWERS.get(key) == []:
            return {"CANCELLED"}
        question = context.window_manager.amber_question.strip()
        QUESTIONS[key] = question
        context.window_manager.amber_section = "ASK"
        context.window_manager.amber_question = ""
        ANSWERS[key] = []
        targets = FIELD[key].get("tags", [key])
        if not targets:
            ANSWERS[key] = ["No scheduled equipment in this room."]
            return {"FINISHED"}
        future = POOL.submit(review.ask, SERVER, " ".join(targets), question)

        def finish():
            if not future.done():
                return 0.25
            try:
                ANSWERS[key] = future.result()
            except Exception:
                ANSWERS[key] = ["Amber unavailable. Check the local dashboard and retry."]
            for window in bpy.context.window_manager.windows:
                for area in window.screen.areas:
                    if area.type == "VIEW_3D":
                        area.tag_redraw()
            return None

        bpy.app.timers.register(finish)
        return {"FINISHED"}


def wrapped(layout, text, width, muted=False):
    lines = layout.column(align=True)
    lines.scale_y = 0.86
    lines.active = not muted
    for line in text.splitlines():
        for part in textwrap.wrap(line, width, break_on_hyphens=False):
            lines.label(text=part)


def draw_flags(layout, record, width):
    if not record["flags"] and not record.get("plan"):
        wrapped(layout, "No flags recorded for this selection.", width)
        if record.get("state") == "unchecked":
            wrapped(layout, "Installation has not been checked.", width)
    for flag in record["flags"]:
        box = layout.box()
        heading = box.row()
        heading.alert = flag["severity"] == "critical"
        heading.label(text=flag["severity"].capitalize() + " · " + flag["subject"], icon="ERROR")
        wrapped(box, flag["message"], width)
        box.separator(factor=0.5)
        wrapped(box, flag["source"], width, muted=True)
    for flag in record.get("plan", []):
        box = layout.box()
        wrapped(box, flag["severity"].upper() + " · " + flag["code"], width)
        wrapped(box, flag["message"], width)


def draw_evidence(layout, record, width):
    wrapped(layout, "Positions in metres on this floor", width, muted=True)
    for text in record["evidence"]:
        box = layout.box()
        ref, _, body = text.partition(" · ")
        wrapped(box, ref, width)
        if body:
            wrapped(box, body, width)
    for flag in record.get("plan", []):
        for citation in flag.get("citations", []):
            wrapped(layout.box(), " · ".join(str(citation[k]) for k in ("doc", "locator", "excerpt")
                                             if citation.get(k)), width)
    if not record["evidence"] and not record.get("plan"):
        wrapped(layout, "No evidence attached to a flag here.", width)


def draw_ask(layout, wm, key, record, width):
    busy = ANSWERS.get(key) == []
    form = layout.column()
    form.enabled = not busy
    form.label(text="Optional question")
    form.prop(wm, "amber_question", text="")
    action = form.row()
    action.scale_y = 1.35
    action.operator("amber.ask", text="Checking records…" if busy else
                    "Ask Amber to resolve" if record["flags"] else "Ask Amber", icon="QUESTION")
    if key not in ANSWERS:
        wrapped(layout, "Leave blank for a review of the selected records. Decisions need your confirmation.",
                width, muted=True)
        return
    if QUESTIONS.get(key):
        wrapped(layout, QUESTIONS[key], width, muted=True)
    if busy:
        return
    answer = ANSWERS[key]
    if len(answer) < 2:
        wrapped(layout.box(), answer[0], width)
        return
    guidance = {
        "issue": "Ask the site engineer to review the exception and document a new inspection.",
        "moved": "Compare the last sighting with the drawing and pending revisions. Request a position check.",
        "not_installed": "Confirm delivery with procurement and request an installation check.",
        "unchecked": "Request an installation check before drawing conclusions.",
    }.get(record.get("state"))
    if guidance:
        box = layout.box()
        box.label(text="Suggested next step", icon="INFO")
        wrapped(box, guidance, width)
    box = layout.box()
    box.label(text="Amber · " + answer[0])
    wrapped(box, answer[1], width)
    if answer[2:]:
        layout.label(text="Sources")
        for source in answer[2:]:
            wrapped(layout, source, width)


class AmberFlags:
    """The same inspector is available on the Amber and Item tabs."""
    bl_label = "Amber flags"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_order = -100

    def draw(self, context):
        obj, layout = context.active_object, self.layout
        width = max(14, int(context.region.width / context.preferences.system.ui_scale / 7.6) - 6)
        if obj is None or "amber_title" not in obj:
            wrapped(layout, "Select equipment or a room on the plan.", width)
            return
        key = obj.get("amber_key")
        if key not in FIELD:
            wrapped(layout, obj["amber_title"], width)
            for line in (obj["amber_flags"] or "No flags.").splitlines():
                box = layout.box()
                box.alert = line.startswith("Critical")
                wrapped(box, line, width)
            return

        wm = context.window_manager
        record = FIELD[key]
        count = len(record["flags"]) + len(record.get("plan", []))
        title = layout.row()
        title.scale_y = 1.15
        title.label(text=key, icon="CUBE" if "state" in record else "HOME")
        status = title.row()
        status.alignment = "RIGHT"
        status.alert = any(f["severity"] == "critical" for f in record["flags"])
        status.label(text=f"{count} flag" if count == 1 else f"{count} flags")
        description = obj["amber_flags"].splitlines()[0] if "state" in record else obj["amber_title"]
        wrapped(layout, description, width)
        layout.separator(factor=0.5)
        tabs = layout.row(align=True)
        tabs.scale_y = 1.3
        tabs.prop(wm, "amber_section", expand=True)
        if "state" in record:
            layout.operator("wm.url_open", text="Review in dashboard", icon="URL").url = SERVER + "/?review=" + key
        if wm.amber_section == "ASK":
            draw_ask(layout, wm, key, record, width)
        else:
            wrapped(layout, "Snapshot at opening", width, muted=True)
            if wm.amber_section == "FLAGS":
                draw_flags(layout, record, width)
            else:
                draw_evidence(layout, record, width)


class AMBER_PT_flags(AmberFlags, bpy.types.Panel):
    bl_category = "Amber"


class AMBER_PT_flags_item(AmberFlags, bpy.types.Panel):
    bl_category = "Item"


def show(frame):
    """The 3D view's camera: orthographic, from the same angle, the whole plan in view."""
    tries = {"n": 0}

    def run():
        try:
            return setup()
        except Exception as exc:  # the UI isn't ready yet: try again shortly
            print(f"view setup: {exc}")
            tries["n"] += 1
            return None if tries["n"] > 120 else 0.5

    def setup():
        done = False
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                if area.type != "VIEW_3D":
                    continue
                space = area.spaces.active
                space.show_region_ui = True
                if FIELD:
                    ui = next((r for r in area.regions if r.type == "UI"), None)
                    if ui and hasattr(ui, "active_panel_category"):
                        try:
                            ui.active_panel_category = "Amber"
                        except (RuntimeError, TypeError):
                            pass
                space.shading.type = "RENDERED"
                space.overlay.show_floor = space.overlay.show_axis_x = space.overlay.show_axis_y = False
                space.clip_end = 10000
                r3d = space.region_3d
                r3d.view_perspective = "ORTHO"
                r3d.view_rotation = VIEW_ANGLE.to_track_quat("Z", "Y")
                r3d.view_location = frame["centre"]
                r3d.view_distance = frame["size"] * 1.05
                area.tag_redraw()
                done = True
        tries["n"] += 1
        # a slow start can run this before the window exists: try again until the 3D view is there
        return None if done or tries["n"] > 120 else 0.5
    bpy.app.timers.register(run, first_interval=1.0)


def follow_dashboard(server, project, seen):
    """Every second, ask the dashboard which equipment is open there; select and frame it here (this project only)."""
    state = {"seq": seen}

    def poll():
        try:
            with urllib.request.urlopen(f"{server}/api/centre/blender/focus", timeout=0.3) as r:
                focus = json.loads(r.read())
        except Exception:
            return 2.0
        if focus["seq"] == state["seq"]:
            return 1.0
        state["seq"] = focus["seq"]
        obj = bpy.data.objects.get(focus.get("tag") or "")
        if obj is None or focus.get("project") not in (None, project):
            return 1.0
        for o in bpy.context.view_layer.objects.selected:
            o.select_set(False)
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        centre = sum((obj.matrix_world @ Vector(v) for v in obj.bound_box), Vector()) / 8
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == "VIEW_3D":
                    area.spaces.active.region_3d.view_location = centre
                    area.spaces.active.region_3d.view_distance = 25
                    area.tag_redraw()
        return 1.0
    bpy.app.timers.register(poll, first_interval=1.0, persistent=True)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    job = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    out, gui = Path(argv[1]), "--gui" in argv
    global FIELD, SERVER
    if job["project"] == "test-dc" and job.get("server"):
        SERVER = job["server"]
        FIELD = review.records(review.request(SERVER, "/api/centre"))
    frame = build(job)
    bpy.ops.wm.save_as_mainfile(filepath=str(out))
    if gui:
        bpy.types.WindowManager.amber_section = bpy.props.EnumProperty(
            items=[("FLAGS", "Flags", "Findings for the current selection"),
                   ("EVIDENCE", "Evidence", "Inspections, sightings and drawing revisions"),
                   ("ASK", "Ask Amber", "Ask about this selection or review next steps")],
            default="FLAGS", options={"SKIP_SAVE"})
        bpy.types.WindowManager.amber_question = bpy.props.StringProperty(
            name="Optional question", maxlen=480, options={"SKIP_SAVE"})
        bpy.utils.register_class(AMBER_OT_ask)
        bpy.utils.register_class(AMBER_PT_flags)
        bpy.utils.register_class(AMBER_PT_flags_item)
        if FIELD:
            first = next((k for k, r in FIELD.items() if "state" in r and r["flags"]
                          and r["flags"][0]["severity"] == "critical"), None)
            if first and bpy.data.objects.get(first):
                bpy.context.view_layer.objects.active = bpy.data.objects[first]
                bpy.data.objects[first].select_set(True)
        show(frame)
        if job.get("server"):
            follow_dashboard(job["server"], job["project"], job.get("focus_seq", 0))
    print(f"built {job['project']} v{job['map']['version']}: {len(bpy.data.objects)} objects")


if __name__ == "__main__":
    main()
