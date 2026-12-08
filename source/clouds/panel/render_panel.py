"""Brume's panel in 3D (Blender, Cycles CPU): the printed panel (make_panel_art.py --print,
as a texture), black knurled knobs, LEDs in their bezels and the FREEZE and TAP push buttons, lit from
the top left with soft shadows, seen straight from the front (orthographic), so every piece
lands on Bitwig's grid exactly as layout.py places it.

Renders (render/, PNG, layout.RENDER_SCALE px per grid unit), each a crop of the same scene:
  bg.png                 the whole panel (knobs at 12 o'clock, LEDs off, FREEZE off)
  knob_<KEY>_<k>.png     knob KEY's cell with the knob turned to position k
  led_<k>.png            QUALITY k's LED cell with that LED lit
  mode_<k>.png           MODE k's LED cell with that LED lit
  freeze_<s>.png         the FREEZE button and its LED, off (0) and on (1)
  tapgate_<s>.png        the TAP button and the Tap gate's LED, off (0) and on (1)
  sync_<s>.png           the SYNC button and its LED, off (0) and on (1)
                         (On: LED lit, cap pressed; the Tap gate On holds TAP pressed)
make_panel_art.py then wraps them into the panel's SVGs.

Copied from Macro 24's (plaits/panel/render_panel.py), the modelling ours.

usage: blender -b -P render_panel.py -- [--samples N] [--what bg,knobs,leds,freeze] [--keys K1,K2]
                                         [--scale PX] [--out DIR]
"""
import argparse
import math
import sys
from pathlib import Path

import bmesh
import bpy

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import layout as L  # noqa: E402

TILT = 15.0             # degrees: the camera looks from a little in front, so knobs show their sides
AMBIENT = 0.24          # world light (uniform sky): soft fill and contact shading
SUN = 3.3               # key light, from the top left
SUN_ELEVATION = 33.0
SUN_AZIMUTH = 135.0     # degrees from +x: from the top left of the panel
SUN_ANGLE = 3.5         # degrees: shadow softness


def args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, default=HERE / "render")
    p.add_argument("--print", dest="print_png", type=Path, default=HERE / "render" / "print.png")
    p.add_argument("--scale", type=int, default=L.RENDER_SCALE)
    p.add_argument("--samples", type=int, default=96)
    p.add_argument("--frame-samples", type=int, default=96)   # as the background: no seams
    p.add_argument("--what", default="bg,knobs,leds,freeze")
    p.add_argument("--keys", default="", help="only these knobs (comma-separated)")
    return p.parse_args(argv)


def srgb(c):
    return tuple(x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c)


# ---------------------------------------------------------------- scene

def scene(a):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = a.samples
    sc.cycles.use_denoising = True
    sc.cycles.seed = 7
    sc.render.use_persistent_data = True
    sc.render.film_transparent = False
    sc.render.resolution_x = L.W * a.scale
    sc.render.resolution_y = L.H * a.scale
    sc.render.resolution_percentage = 100
    sc.view_settings.view_transform = "Standard"
    sc.view_settings.look = "None"
    fmt = sc.render.image_settings
    fmt.file_format = "PNG"
    fmt.color_mode = "RGB"
    fmt.color_depth = "8"
    world = bpy.data.worlds.new("world")
    world.use_nodes = True
    bg = world.node_tree.nodes["Background"]
    bg.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    bg.inputs["Strength"].default_value = AMBIENT
    sc.world = world
    cam = bpy.data.cameras.new("cam")
    cam.type = "ORTHO"
    cam.ortho_scale = L.W
    cam.clip_end = 400.0
    cam_obj = bpy.data.objects.new("cam", cam)
    # Tilted by TILT about x, looking a little towards the panel's top. Everything is built in
    # panel units under ROOT, stretched in y by 1 / cos(TILT): the panel's plane (z = 0) then
    # projects exactly onto Bitwig's grid, and a height z shows z sin(TILT) higher.
    t = math.radians(TILT)
    cam_obj.rotation_euler = (t, 0.0, 0.0)
    centre = (L.W / 2, -L.H / 2 / math.cos(t), 0.0)
    cam_obj.location = (centre[0], centre[1] - 150.0 * math.sin(t), 150.0 * math.cos(t))
    sc.collection.objects.link(cam_obj)
    sc.camera = cam_obj
    sun = bpy.data.lights.new("sun", "SUN")
    sun.energy = SUN
    sun.angle = math.radians(SUN_ANGLE)
    sun_obj = bpy.data.objects.new("sun", sun)
    # pointing down towards the bottom right: rotate -Z towards the direction of travel
    el, az = math.radians(SUN_ELEVATION), math.radians(SUN_AZIMUTH)
    from mathutils import Vector
    towards = -Vector((math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el)))
    sun_obj.rotation_euler = towards.to_track_quat("-Z", "Y").to_euler()
    sc.collection.objects.link(sun_obj)
    # a soft box over the top left: broad highlights on the knobs' caps and bevels
    box = bpy.data.lights.new("softbox", "AREA")
    box.energy = 42000.0
    box.size = 50.0
    box_obj = bpy.data.objects.new("softbox", box)
    box_obj.location = (L.W / 2 - 70.0, 40.0, 90.0)
    box_obj.rotation_euler = (Vector((L.W / 2, -L.H / 2, 0.0)) - box_obj.location).to_track_quat("-Z", "Y").to_euler()
    sc.collection.objects.link(box_obj)
    # a cool rim light, low from the bottom right: lights the far edges of the knobs and
    # bevels, so they stand off the panel
    rim = bpy.data.lights.new("rim", "AREA")
    rim.energy = 9000.0
    rim.size = 30.0
    rim.color = (0.85, 0.9, 1.0)
    rim_obj = bpy.data.objects.new("rim", rim)
    rim_obj.location = (L.W / 2 + 90.0, -L.H - 60.0, 28.0)
    rim_obj.rotation_euler = (Vector((L.W / 2, -L.H / 2, 2.0)) - rim_obj.location).to_track_quat("-Z", "Y").to_euler()
    sc.collection.objects.link(rim_obj)
    global ROOT
    ROOT = bpy.data.objects.new("root", None)
    ROOT.scale = (1.0, 1.0 / math.cos(t), 1.0)
    sc.collection.objects.link(ROOT)
    return sc


def material(name, base, rough=0.5, spec=0.5, coat=0.0, coat_rough=0.1):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = m.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*base, 1.0)
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Specular IOR Level"].default_value = spec
    bsdf.inputs["Coat Weight"].default_value = coat
    bsdf.inputs["Coat Roughness"].default_value = coat_rough
    return m


def fine_grain(m, scale, strength, stretch=1.0):
    """A fine noise relief (a satin plastic's or a powder coat's), stretched along x if asked."""
    nodes, links = m.node_tree.nodes, m.node_tree.links
    coords = nodes.new("ShaderNodeTexCoord")
    mapping = nodes.new("ShaderNodeMapping")
    mapping.inputs["Scale"].default_value = (scale / stretch, scale, scale)
    links.new(coords.outputs["Object"], mapping.inputs["Vector"])
    noise = nodes.new("ShaderNodeTexNoise")
    noise.inputs["Detail"].default_value = 3.0
    links.new(mapping.outputs["Vector"], noise.inputs["Vector"])
    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = strength
    bump.inputs["Distance"].default_value = 0.01
    links.new(noise.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], nodes["Principled BSDF"].inputs["Normal"])


ROOT = None


def link(obj):
    bpy.context.scene.collection.objects.link(obj)
    if ROOT is not None and obj is not ROOT:
        obj.parent = ROOT
    return obj


def rise(z):
    """How far (grid units) a height z shows up the image."""
    return z * math.sin(math.radians(TILT))


def mesh_object(name, bm, mat, smooth=True):
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    if smooth:
        for poly in mesh.polygons:
            poly.use_smooth = True
    mesh.materials.append(mat)
    return link(bpy.data.objects.new(name, mesh))


def bevel(obj, width, segments=3):
    mod = obj.modifiers.new("bevel", "BEVEL")
    mod.width = width
    mod.segments = segments
    mod.limit_method = "ANGLE"
    mod.angle_limit = math.radians(40)
    return obj


def disc_prism(name, mat, radius_of, z0, z1, n, top_scale=1.0):
    """A prism round the origin: radius_of(angle) at the bottom, scaled by top_scale at the top."""
    bm = bmesh.new()
    rings = []
    for z, s in ((z0, 1.0), (z1, top_scale)):
        ring = []
        for j in range(n):
            a = 2 * math.pi * j / n
            r = radius_of(a) * s
            ring.append(bm.verts.new((r * math.cos(a), r * math.sin(a), z)))
        rings.append(ring)
    for j in range(n):
        bm.faces.new((rings[0][j], rings[0][(j + 1) % n], rings[1][(j + 1) % n], rings[1][j]))
    bm.faces.new(rings[1])
    bm.faces.new(list(reversed(rings[0])))
    return mesh_object(name, bm, mat)


def bar(name, mat, x0, x1, half_width, z0, z1):
    """A box along +y from y = x0 to x1 (the pointer's direction is +y: 12 o'clock)."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        x, y, z = v.co
        v.co = (x * 2 * half_width, x0 + (y + 0.5) * (x1 - x0), z0 + (z + 0.5) * (z1 - z0))
    return mesh_object(name, bm, mat, smooth=False)


# ---------------------------------------------------------------- the pieces

def panel(print_png):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(L.W / 2, -L.H / 2, -0.5))
    obj = bpy.context.object
    obj.scale = (L.W, L.H, 1.0)
    obj.parent = ROOT
    m = material("panel", (1, 1, 1), rough=0.55, spec=0.35)
    nodes, links = m.node_tree.nodes, m.node_tree.links
    coords = nodes.new("ShaderNodeTexCoord")
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(str(print_png))
    tex.extension = "EXTEND"
    tex.interpolation = "Cubic"
    links.new(coords.outputs["Generated"], tex.inputs["Vector"])
    links.new(tex.outputs["Color"], nodes["Principled BSDF"].inputs["Base Color"])
    fine_grain(m, 3.0, 0.05, stretch=12.0)   # a faint brushed grain along x
    obj.data.materials.append(m)
    return obj


BLACK = None
BLACK_PRESSED = None
WHITE = None
RUBBER = None
CAP = None


def cutter(name, bm, root):
    """A boolean operand, parented to the knob (it turns with it), left out of the render."""
    obj = mesh_object(name, bm, BLACK, smooth=False)
    obj.parent = root
    obj.hide_render = True
    obj.display_type = "WIRE"
    return obj


def subtract(obj, cut):
    mod = obj.modifiers.new(f"cut_{cut.name}", "BOOLEAN")
    mod.operation = "DIFFERENCE"
    mod.solver = "EXACT"
    mod.object = cut


def knob(key):
    """Macro 24's light knob: a thick black rubbery ring, finely knurled, its top rounded, a
    light grey cap set into it, the index a light notch across the ring. Parented to an empty
    at its centre, turned by its z rotation."""
    _, x, y, d, *_ = L.KNOBS[key]
    cx, cy = x + d / 2, -(y + d / 2)
    R = 0.45 * d
    root = link(bpy.data.objects.new(f"knob_{key}", None))
    hb = 0.36 * d
    rc = 0.56 * R
    root.location = (cx, cy - rise(hb) / 2, 0.0)
    ridges = 48 if d >= 10 else 40
    body = disc_prism(f"ring_{key}", RUBBER, lambda a: R * (0.975 + 0.025 * (0.5 + 0.5 * math.cos(a * ridges))),
                      0.0, hb, ridges * 6, top_scale=0.92)
    body.parent = root
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=96, radius1=rc + 0.012 * d, radius2=rc + 0.012 * d, depth=1.0)
    for v in bm.verts:
        v.co.z = v.co.z + hb - 0.05 * d + 0.5
    well = cutter(f"well_{key}", bm, root)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        vx, vy, vz = v.co
        v.co = (vx * 0.11 * d, rc - 0.02 * d + (vy + 0.5) * (R * 1.3 - rc), hb - 0.075 * d + (vz + 0.5))
    notch = cutter(f"notch_{key}", bm, root)
    subtract(body, well)
    subtract(body, notch)
    bevel(body, 0.075 * d, 5)
    cap = disc_prism(f"cap_{key}", CAP, lambda a: rc, hb - 0.08 * d, hb - 0.025 * d, 128, top_scale=0.985)
    bevel(cap, 0.018 * d, 3)
    inlay = bar(f"index_{key}", CAP, rc - 0.01 * d, R * 0.97, 0.045 * d, hb - 0.1 * d, hb - 0.07 * d)
    for part in (cap, inlay):
        part.parent = root
    return root


def led(name, x, y, r):
    """A clear LED dome in a pale bezel; returns (dome, lamp) to light it."""
    bezel = disc_prism(f"bezel_{name}", BEZEL, lambda a: r * 1.45, -0.05, 0.18, 64)
    bezel.location = (x, -y, 0.0)
    bevel(bezel, 0.06, 3)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=r, location=(x, -y, 0.12))
    dome = bpy.context.object
    dome.parent = ROOT
    dome.name = f"dome_{name}"
    dome.scale = (1.0, 1.0, 0.55)
    for poly in dome.data.polygons:
        poly.use_smooth = True
    dome.data.materials.append(LED_OFF)
    lamp_data = bpy.data.lights.new(f"lamp_{name}", "POINT")
    lamp_data.energy = 0.0
    lamp = link(bpy.data.objects.new(f"lamp_{name}", lamp_data))
    lamp.location = (x, -y, 0.9)
    return dome, lamp


def light_up(dome, lamp, colour, on):
    """Lit: an emissive dome that lights nothing else (Cycles would light the panel up to the
    cell's edge, a pale square); make_panel_art.py paints the glow, fading inside the cell."""
    if on:
        m = material(f"lit_{dome.name}", colour, rough=0.2)
        bsdf = m.node_tree.nodes["Principled BSDF"]
        bsdf.inputs["Emission Color"].default_value = (*colour, 1.0)
        bsdf.inputs["Emission Strength"].default_value = 2.2   # stays coloured, not clipped white
        dome.data.materials[0] = m
        dome.visible_diffuse = dome.visible_glossy = dome.visible_transmission = False
    else:
        dome.data.materials[0] = LED_OFF
        dome.visible_diffuse = dome.visible_glossy = dome.visible_transmission = True
    lamp.data.energy = 0.0


def push_button(name, x, y, r):
    ring = disc_prism(f"{name}_ring", BLACK, lambda a: r * 1.22, -0.05, 0.25, 96)
    ring.location = (x, -y, 0.0)
    bevel(ring, 0.08, 3)
    cap = disc_prism(f"{name}_cap", BLACK, lambda a: r, 0.0, 0.85, 96, top_scale=0.96)
    cap.location = (x, -y, 0.0)
    bevel(cap, 0.22, 5)
    return cap


PRESS_DEPTH = 0.45     # how far a latched cap sinks: its top 0.15 above the ring (deeper, the ring covers it)


def press(cap, down):
    """A latched (On) button: its cap sunk and a shade darker (less sheen: it sits in the
    ring's shadow); up: as modeled."""
    cap.location.z = -PRESS_DEPTH if down else 0.0
    cap.data.materials[0] = BLACK_PRESSED if down else BLACK


# ---------------------------------------------------------------- rendering

def render(sc, path, cell=None, samples=None):
    r = sc.render
    if cell:
        x, y, w, h = L.render_cell(cell)
        r.use_border = True
        r.use_crop_to_border = True
        # a quarter pixel in: exact fractions can land a hair under a pixel edge, which Blender
        # then rounds down
        q = 0.25 / r.resolution_x
        qy = 0.25 / r.resolution_y
        r.border_min_x, r.border_max_x = x / L.W + q, (x + w) / L.W + q
        r.border_min_y, r.border_max_y = (L.H - y - h) / L.H + qy, (L.H - y) / L.H + qy
    else:
        r.use_border = False
    sc.cycles.samples = samples or sc.cycles.samples
    r.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    print("rendered", path, flush=True)


def knob_angle(key, k):
    m = L.pointers(key)
    return -math.radians(-L.SWEEP / 2 + L.SWEEP * k / (m - 1))   # clockwise from 12 o'clock


def main():
    global BLACK, BLACK_PRESSED, WHITE, BEZEL, LED_OFF, RUBBER, CAP
    a = args()
    a.out.mkdir(parents=True, exist_ok=True)
    what = set(a.what.split(","))
    sc = scene(a)
    BLACK = material("black", srgb((0.055, 0.055, 0.06)), rough=0.36, spec=0.55, coat=0.35, coat_rough=0.22)
    fine_grain(BLACK, 900.0, 0.08)
    BLACK_PRESSED = material("black_pressed", srgb((0.032, 0.032, 0.036)), rough=0.5, spec=0.4, coat=0.15,
                             coat_rough=0.3)
    fine_grain(BLACK_PRESSED, 900.0, 0.08)
    WHITE = material("white", srgb((0.93, 0.93, 0.91)), rough=0.5)
    RUBBER = material("rubber", srgb((0.045, 0.045, 0.05)), rough=0.55, spec=0.45, coat=0.1, coat_rough=0.4)
    fine_grain(RUBBER, 700.0, 0.12)
    CAP = material("cap", srgb((0.76, 0.77, 0.79)), rough=0.42, spec=0.5)   # a cool light grey
    fine_grain(CAP, 500.0, 0.05)
    BEZEL = material("bezel", srgb((0.80, 0.81, 0.82)), rough=0.35, spec=0.5)
    LED_OFF = material("led_off", srgb((0.90, 0.90, 0.89)), rough=0.12, spec=0.7)
    bsdf = LED_OFF.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Subsurface Weight"].default_value = 0.6
    bsdf.inputs["Subsurface Radius"].default_value = (0.3, 0.3, 0.3)
    panel(a.print_png)
    knobs = {key: knob(key) for key in L.KNOBS}
    leds = [led(f"q{k}", *L.quality_led_centre(k), L.LED_R) for k in range(len(L.QUALITY))]
    mode_leds = [led(f"m{k}", *L.mode_led_centre(k), L.LED_R) for k in range(len(L.MODES))]
    freeze_cap = push_button("freeze", *L.FREEZE_BUTTON)
    tap_cap = push_button("tap", *L.TAP_BUTTON)
    freeze_led = led("freeze", *L.FREEZE_LED, L.LED_R)
    tap_led = led("tapgate", *L.TAP_LED, L.LED_R)
    sync_cap = push_button("sync", *L.SYNC_BUTTON)
    sync_led = led("sync", *L.SYNC_LED, L.LED_R)

    samples, frame = a.samples, a.frame_samples
    if "bg" in what:
        render(sc, a.out / "bg.png", samples=samples)
    keys = [k for k in a.keys.split(",") if k] or list(L.KNOBS)
    if "knobs" in what:
        for key in keys:
            for k in range(L.pointers(key)):
                knobs[key].rotation_euler.z = knob_angle(key, k)
                render(sc, a.out / f"knob_{key}_{k}.png", L.knob_cell(key), frame)
            knobs[key].rotation_euler.z = 0.0
    if "leds" in what:
        for k, (dome, lamp) in enumerate(leds):
            light_up(dome, lamp, srgb(L.ACCENT), True)
            render(sc, a.out / f"led_{k}.png", L.led_cell(k), frame)
            light_up(dome, lamp, None, False)
        for k, (dome, lamp) in enumerate(mode_leds):
            light_up(dome, lamp, srgb(L.ACCENT), True)
            render(sc, a.out / f"mode_{k}.png", L.mode_led_cell(k), frame)
            light_up(dome, lamp, None, False)
    if "freeze" in what:
        # On: the LED lit and the cap pressed (the Tap gate On holds TAP down)
        for name, cap, the_led, colour, cell in (
                ("freeze", freeze_cap, freeze_led, L.FREEZE_COLOUR, L.FREEZE_ART_CELL),
                ("tapgate", tap_cap, tap_led, L.ACCENT, L.TAP_ART_CELL),
                ("sync", sync_cap, sync_led, L.ACCENT, L.SYNC_ART_CELL)):
            for state in (0, 1):
                light_up(*the_led, srgb(colour), state == 1)
                press(cap, state == 1)
                render(sc, a.out / f"{name}_{state}.png", cell, frame)
            light_up(*the_led, None, False)
            press(cap, False)


main()
