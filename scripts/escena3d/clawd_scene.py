"""Escena 3D del perfil: Clawd (mascota de Claude) como figura de vinilo junto a un mini CRT con la terminal SRGO.

Se renderiza una sola vez en local (no en Actions) y solo se suben los WebP resultantes a assets/.
  1. Textura de la pantalla: abrir pantalla.html en Chrome sin cabeza a 1024x768 y guardarla como pantalla.png
     chrome --headless=new --force-prefers-reduced-motion --window-size=1024,768 --screenshot=pantalla.png pantalla.html
  2. Fotogramas (80 por variante, ~15 s cada uno en CPU):
     blender -b --factory-startup --python clawd_scene.py -- --variant night --out frames --frames 0-79
     blender -b --factory-startup --python clawd_scene.py -- --variant day   --out frames --frames 0-79
  3. WebP animado y fotograma quieto:
     blender -b --factory-startup --python webp_anim.py -- --dir frames --prefix night              --out ../../assets/escritorio-dark.webp --still ../../assets/escritorio-dark-quieto.webp
     (igual con --prefix day y escritorio-light*.webp)

Sin keyframes: cada fotograma se coloca desde Python y se renderiza. Escala real en metros.
"""
import argparse
import math
import os
import random
import sys

import bpy
from mathutils import Vector

# ----------------------------------------------------------------------------- argumentos
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
ap = argparse.ArgumentParser()
ap.add_argument("--variant", default="night", choices=["night", "day"])
ap.add_argument("--out", required=True)
ap.add_argument("--pose", default=None, help="still: monitor | camera | blink | hop")
ap.add_argument("--frames", default=None, help="rango de fotogramas a renderizar, p.ej. 0-79")
ap.add_argument("--res", default="1080x408")
ap.add_argument("--spp", type=int, default=128)
ap.add_argument("--screen", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "pantalla.png"))
ap.add_argument("--fmt", default="PNG", choices=["PNG", "WEBP", "JPEG"])
A = ap.parse_args(argv)

FPS, NFRAMES = 20, 80          # bucle de 4 s
SCREEN_EM = 2.6 if A.variant == "night" else 6.0
U = 0.0075                     # ancho de un "pixel" de Clawd: la figura mide ~12 cm


def srgb(h):
    """#RRGGBB -> color lineal (los colores de los nodos son lineales)."""
    h = h.lstrip("#")
    out = []
    for i in (0, 2, 4):
        c = int(h[i:i + 2], 16) / 255
        out.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return (*out, 1.0)


# ----------------------------------------------------------------------------- escena limpia
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for coll in (bpy.data.meshes, bpy.data.materials, bpy.data.lights, bpy.data.cameras):
    for d in list(coll):
        coll.remove(d)
sc = bpy.context.scene
sc.render.engine = "CYCLES"
sc.cycles.device = "CPU"


# ----------------------------------------------------------------------------- materiales
def principled(name, color, rough=0.5, **inputs):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    p = m.node_tree.nodes["Principled BSDF"]
    p.inputs["Base Color"].default_value = color
    p.inputs["Roughness"].default_value = rough
    for k, v in inputs.items():
        p.inputs[k.replace("_", " ")].default_value = v
    return m


def add_bump_noise(m, scale=900.0, strength=0.04, rough_var=None):
    """Grano fino de plastico: ruido a la normal y, si se pide, variacion de rugosidad."""
    nt = m.node_tree
    p = nt.nodes["Principled BSDF"]
    tc = nt.nodes.new("ShaderNodeTexCoord")
    nz = nt.nodes.new("ShaderNodeTexNoise")
    nz.inputs["Scale"].default_value = scale
    nz.inputs["Detail"].default_value = 6.0
    nt.links.new(tc.outputs["Object"], nz.inputs["Vector"])
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = strength
    nt.links.new(nz.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], p.inputs["Normal"])
    if rough_var:
        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.inputs["To Min"].default_value, mr.inputs["To Max"].default_value = rough_var
        nt.links.new(nz.outputs["Fac"], mr.inputs["Value"])
        nt.links.new(mr.outputs["Result"], p.inputs["Roughness"])


M_CLAWD = principled("clawd_vinilo", srgb("#DA6D45"), 0.42,
                     Subsurface_Weight=0.18, Subsurface_Scale=0.004, Coat_Weight=0.3, Coat_Roughness=0.25)
add_bump_noise(M_CLAWD, scale=1400, strength=0.025, rough_var=(0.36, 0.5))
M_EYE = principled("ojo", (0.006, 0.006, 0.007, 1), 0.12, Coat_Weight=1.0, Coat_Roughness=0.05)
M_BEIGE = principled("plastico_beige", srgb("#C9BFA6"), 0.55)
add_bump_noise(M_BEIGE, scale=700, strength=0.03, rough_var=(0.48, 0.62))
M_DARK = principled("plastico_negro", (0.012, 0.012, 0.013, 1), 0.45)
M_KEY = principled("tecla", (0.02, 0.02, 0.022, 1), 0.38)
add_bump_noise(M_KEY, scale=500, strength=0.02)
M_KEY_AMBER = principled("tecla_ambar", srgb("#FFB000"), 0.35, Subsurface_Weight=0.1, Subsurface_Scale=0.003)
M_LED = principled("led", (0.1, 1.0, 0.3, 1), 0.3, Emission_Color=(0.1, 1.0, 0.3, 1), Emission_Strength=6.0)


def wood_material():
    m = bpy.data.materials.new("nogal")
    m.use_nodes = True
    nt = m.node_tree
    p = nt.nodes["Principled BSDF"]
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (2.0, 40.0, 2.0)          # vetas alargadas en X
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
    nz = nt.nodes.new("ShaderNodeTexNoise")
    nz.inputs["Scale"].default_value = 3.0
    nz.inputs["Detail"].default_value = 12.0
    nz.inputs["Distortion"].default_value = 1.6
    nt.links.new(mp.outputs["Vector"], nz.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.35
    ramp.color_ramp.elements[0].color = srgb("#2A1810")
    ramp.color_ramp.elements[1].position = 0.7
    ramp.color_ramp.elements[1].color = srgb("#5A3822")
    nt.links.new(nz.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], p.inputs["Base Color"])
    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["To Min"].default_value, mr.inputs["To Max"].default_value = (0.28, 0.45) if A.variant == "night" else (0.45, 0.62)
    nt.links.new(nz.outputs["Fac"], mr.inputs["Value"])
    nt.links.new(mr.outputs["Result"], p.inputs["Roughness"])
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.08
    nt.links.new(nz.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], p.inputs["Normal"])
    p.inputs["Coat Weight"].default_value = 0.25 if A.variant == "night" else 0.1   # barniz satinado
    p.inputs["Coat Roughness"].default_value = 0.3
    return m


def screen_material(path):
    m = bpy.data.materials.new("pantalla_crt")
    m.use_nodes = True
    nt = m.node_tree
    p = nt.nodes["Principled BSDF"]
    p.inputs["Base Color"].default_value = (0.004, 0.004, 0.004, 1)
    p.inputs["Roughness"].default_value = 0.08
    p.inputs["Coat Weight"].default_value = 1.0           # cristal del tubo
    p.inputs["Coat Roughness"].default_value = 0.04 if A.variant == "night" else 0.2
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(path)
    tex.extension = "CLIP"
    nt.links.new(tex.outputs["Color"], p.inputs["Emission Color"])
    p.inputs["Emission Strength"].default_value = SCREEN_EM
    return m


# ----------------------------------------------------------------------------- geometria
def box(name, size, loc, mat, bevel=0.0, segs=4, parent=None):
    sx, sy, sz = size
    x, y, z = (s / 2 for s in size)
    verts = [(-x, -y, -z), (x, -y, -z), (x, y, -z), (-x, y, -z), (-x, -y, z), (x, -y, z), (x, y, z), (-x, y, z)]
    faces = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    ob = bpy.data.objects.new(name, me)
    sc.collection.objects.link(ob)
    ob.location = loc
    ob.data.materials.append(mat)
    if bevel:
        bv = ob.modifiers.new("bisel", "BEVEL")
        bv.width = bevel
        bv.segments = segs
        bv.harden_normals = True
        for poly in me.polygons:
            poly.use_smooth = True
    if parent:
        ob.parent = parent
    return ob


def empty(name, loc=(0, 0, 0), parent=None):
    e = bpy.data.objects.new(name, None)
    sc.collection.objects.link(e)
    e.location = loc
    if parent:
        e.parent = parent
    return e


def build_clawd(at):
    """Figura a partir del logo de bloques: 18 x 5 pixeles de 1u x 2u, con 6u de fondo."""
    rig = empty("clawd", at)
    body = empty("clawd_cuerpo", (0, 0, 0), rig)          # para estirar/encoger sin mover los pies
    D = 6 * U
    box("tronco", (12 * U, D, 8 * U), (0, 0, 6 * U), M_CLAWD, bevel=0.9 * U, parent=body)
    for sx in (-1, 1):
        box(f"brazo_{sx}", (2.2 * U, 3.6 * U, 2 * U), (sx * 7 * U, 0, 5 * U), M_CLAWD, bevel=0.6 * U, parent=body)
    legs = []
    for c in (4, 6, 11, 13):
        legs.append(box(f"pata_{c}", (1 * U, 2.2 * U, 2.3 * U), ((c - 8.5) * U, -0.6 * U, 1.15 * U), M_CLAWD,
                         bevel=0.35 * U, parent=rig))
    eyes = []
    for c in (5, 12):
        e = box(f"ojo_{c}", (1.05 * U, 0.5 * U, 2 * U), ((c - 8.5) * U, -D / 2 + 0.12 * U, 7 * U), M_EYE,
                bevel=0.2 * U, parent=body)
        eyes.append(e)
    focus = empty("foco", (0, -D / 2, 7 * U), body)
    return rig, body, eyes, legs, focus


def build_monitor(at, rot_z, img):
    mon = empty("monitor", at)
    mon.rotation_euler = (0, 0, rot_z)
    W, H = 0.17, 0.15
    box("carcasa", (W, 0.10, H), (0, 0, H / 2 + 0.012), M_BEIGE, bevel=0.008, parent=mon)
    box("tubo", (0.13, 0.11, 0.11), (0, 0.095, 0.085), M_BEIGE, bevel=0.012, parent=mon)
    box("pie", (0.12, 0.09, 0.012), (0, 0.02, 0.006), M_BEIGE, bevel=0.003, parent=mon)
    box("marco", (0.142, 0.006, 0.112), (0, -0.0505, 0.094), M_DARK, bevel=0.004, parent=mon)
    # pantalla abombada con UV
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=40, y_subdivisions=30, size=1.0)
    scr = bpy.context.active_object
    scr.name = "pantalla"
    sw, sh = 0.128, 0.096
    for v in scr.data.vertices:
        x, y = v.co.x, v.co.y                       # en [-0.5, 0.5]
        bulge = 0.006 * (1 - (2 * x) ** 2) * (1 - (2 * y) ** 2)
        v.co = Vector((x * sw, -bulge, y * sh))
    for poly in scr.data.polygons:
        poly.use_smooth = True
    scr.data.materials.append(screen_material(img))
    scr.parent = mon
    scr.location = (0, -0.0545, 0.094)
    # detalles: LED, rejilla y rotulo
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.0018, location=(0, 0, 0))
    led = bpy.context.active_object
    led.data.materials.append(M_LED)
    led.parent = mon
    led.location = (0.066, -0.0505, 0.026)
    for i in range(5):
        box(f"ranura_{i}", (0.03, 0.002, 0.0016), (-0.05 + 0.0 * i, -0.0505, 0.022 + i * 0.0035), M_DARK, parent=mon)
    cu = bpy.data.curves.new("rotulo", "FONT")
    cu.body = "SRGO"
    cu.size = 0.010
    cu.extrude = 0.0004
    cu.align_x = "CENTER"
    txt = bpy.data.objects.new("rotulo", cu)
    sc.collection.objects.link(txt)
    txt.data.materials.append(M_DARK)
    txt.parent = mon
    txt.location = (0, -0.0505, 0.026)
    txt.rotation_euler = (math.radians(90), 0, 0)
    return mon, scr


def build_keyboard(at, rot_z):
    kb = empty("teclado", at)
    kb.rotation_euler = (0, 0, rot_z)
    cols, rows, k, gap = 13, 4, 0.0165, 0.0025
    w = cols * (k + gap) + 0.012
    d = rows * (k + gap) + 0.012
    box("base_teclado", (w, d, 0.014), (0, 0, 0.007), M_DARK, bevel=0.003, parent=kb)
    for r in range(rows):
        for c in range(cols):
            amber = r == rows - 1 and c in (1, 2)            # F1 y F2 en la fila de arriba
            x = -w / 2 + 0.006 + (k + gap) * c + k / 2
            y = -d / 2 + 0.006 + (k + gap) * r + k / 2
            box(f"tecla_{r}_{c}", (k, k, 0.009), (x, y, 0.0185 + r * 0.0012), M_KEY_AMBER if amber else M_KEY,
                bevel=0.0022, segs=3, parent=kb)
    return kb


def light(name, kind, loc, target, energy, color, size=0.1):
    ld = bpy.data.lights.new(name, kind)
    ld.energy = energy
    ld.color = color[:3]
    if kind == "AREA":
        ld.shape = "DISK"
        ld.size = size
    ob = bpy.data.objects.new(name, ld)
    sc.collection.objects.link(ob)
    ob.location = loc
    d = Vector(target) - Vector(loc)
    ob.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    return ob


def emissive(name, color, strength):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        if n.type != "OUTPUT_MATERIAL":
            nt.nodes.remove(n)
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = color
    em.inputs["Strength"].default_value = strength
    nt.links.new(em.outputs["Emission"], nt.nodes["Material Output"].inputs["Surface"])
    return m


def world(color, strength):
    w = sc.world or bpy.data.worlds.new("mundo")
    sc.world = w
    w.use_nodes = True
    bg = w.node_tree.nodes["Background"]
    bg.inputs["Color"].default_value = color
    bg.inputs["Strength"].default_value = strength


# ----------------------------------------------------------------------------- montaje
desk = box("escritorio", (1.6, 0.9, 0.03), (0.0, 0.18, -0.015), wood_material(), bevel=0.004)
CLAWD_AT = (-0.105, -0.03, 0.0)
rig, body, eyes, legs, focus = build_clawd(CLAWD_AT)
mon, scr = build_monitor((0.12, 0.07, 0.0), math.radians(-24), A.screen)
mon.scale = (0.92, 0.92, 0.92)
kb = build_keyboard((0.215, -0.17, 0.0), math.radians(-8))

cam_d = bpy.data.cameras.new("camara")
cam_d.lens = 70
cam_d.sensor_fit = "HORIZONTAL"
cam_d.sensor_width = 36
cam_d.dof.use_dof = True
cam_d.dof.focus_object = focus
cam_d.dof.aperture_fstop = 3.2 if A.variant == "night" else 4.0
cam_d.dof.aperture_blades = 7
cam = bpy.data.objects.new("camara", cam_d)
sc.collection.objects.link(cam)
cam.location = (0.02, -1.05, 0.137)
look = Vector((0.04, 0.02, 0.078)) - cam.location
cam.rotation_euler = look.to_track_quat("-Z", "Y").to_euler()
sc.camera = cam

if A.variant == "night":
    world(srgb("#05070C"), 1.0)
    light("lampara", "AREA", (-0.42, -0.34, 0.40), (-0.08, 0.0, 0.04), 12.0, srgb("#FFC08A"), 0.10)
    light("contraluz", "AREA", (0.35, 0.55, 0.30), (-0.05, 0.0, 0.05), 4.0, srgb("#8FB4FF"), 0.35)
    # luces de la ciudad tras la ventana: bokeh
    rnd = random.Random(7)
    palette = [("#FFB46B", 20), ("#FFD9A0", 15), ("#9EC2FF", 12), ("#FF8A5C", 17), ("#FFFFFF", 9)]
    for i in range(48):
        hexc, st = rnd.choice(palette)
        bpy.ops.mesh.primitive_uv_sphere_add(radius=rnd.uniform(0.006, 0.016), segments=12, ring_count=8,
                                             location=(rnd.uniform(-1.4, 1.6), rnd.uniform(2.4, 3.8),
                                                       rnd.uniform(-0.12, 0.32)))
        bpy.context.active_object.data.materials.append(emissive(f"ciudad_{i}", srgb(hexc), st))
    sc.view_settings.exposure = 0.3
else:
    world(srgb("#C9D3DE"), 0.55)
    bpy.ops.mesh.primitive_plane_add(size=1, location=(0.1, 1.6, 0.35))
    win = bpy.context.active_object
    win.scale = (2.6, 1.0, 1.4)
    win.rotation_euler = (math.radians(90), 0, 0)
    win.data.materials.append(emissive("ventana", srgb("#EEF4FF"), 2.2))
    win.visible_shadow = False                           # deja pasar el sol
    for i, x in enumerate((-0.55, 0.15, 0.85)):          # parteluces de la ventana, desenfocados
        box(f"parteluz_{i}", (0.05, 0.05, 1.6), (x, 1.55, 0.35), M_DARK)
    light("ventana_luz", "AREA", (-0.7, 0.6, 0.7), (0.0, 0.0, 0.04), 15.0, srgb("#F4F7FF"), 1.2)
    sol = bpy.data.lights.new("sol", "SUN")                # sol de tarde: sombras de los parteluces en la mesa
    sol.energy = 9.0
    sol.angle = math.radians(1.2)
    sol.color = srgb("#FFDDB0")[:3]
    so = bpy.data.objects.new("sol", sol)
    sc.collection.objects.link(so)
    so.rotation_euler = (Vector((0.0, 0.0, 0.0)) - Vector((-0.9, 1.4, 1.1))).to_track_quat("-Z", "Y").to_euler()
    light("relleno", "AREA", (-0.5, -0.9, 0.5), (0.0, 0.0, 0.05), 10.0, srgb("#FFF3E4"), 1.0)
    sc.view_settings.exposure = 0.0

for look_name in ("AgX - Medium High Contrast", "AgX - Punchy"):
    try:
        sc.view_settings.look = look_name
        break
    except Exception:
        pass

# ----------------------------------------------------------------------------- animacion
FACE_MON = math.radians(55)


def ease(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def pose_at(f):
    """Fotograma f de 0 a 79: mira el monitor, se gira a camara, parpadea, salta y vuelve."""
    t = f / FPS
    rot = FACE_MON
    if 1.0 <= t < 1.6:
        rot = FACE_MON * (1 - ease((t - 1.0) / 0.6))
    elif 1.6 <= t < 3.3:
        rot = 0.0
    elif 3.3 <= t < 3.9:
        rot = FACE_MON * ease((t - 3.3) / 0.6)
    rig.rotation_euler = (0, 0, rot)
    # parpadeo
    blink = 1.0
    for t0 in (1.75, 3.05):
        if t0 <= t < t0 + 0.18:
            blink = 0.12 + 0.88 * abs((t - t0) / 0.09 - 1)
    for e in eyes:
        e.scale = (1, 1, blink)
    # salto con anticipacion y aplastamiento
    z, sq = 0.0, 1.0
    if 2.1 <= t < 2.25:                                    # agacharse
        sq = 1 - 0.12 * math.sin(math.pi * (t - 2.1) / 0.15)
    elif 2.25 <= t < 2.75:                                 # vuelo
        u = (t - 2.25) / 0.5
        z = 0.018 * 4 * u * (1 - u)
        sq = 1 + 0.07 * math.sin(math.pi * u)
    elif 2.75 <= t < 2.9:                                  # aterrizaje
        sq = 1 - 0.09 * math.sin(math.pi * (t - 2.75) / 0.15)
    rig.location = (CLAWD_AT[0], CLAWD_AT[1], CLAWD_AT[2] + z)
    body.scale = (1 + (1 - sq) * 0.5, 1 + (1 - sq) * 0.5, sq)
    # la pantalla no parpadea: asi solo cambia la zona de Clawd y el WebP animado pesa poco


STILLS = {"monitor": 0, "camera": 33, "blink": 37, "hop": 50}

# ----------------------------------------------------------------------------- render
w, h = (int(v) for v in A.res.split("x"))
r = sc.render
r.resolution_x, r.resolution_y, r.resolution_percentage = w, h, 100
r.fps = FPS
sc.cycles.samples = A.spp
sc.cycles.use_adaptive_sampling = True
sc.cycles.adaptive_threshold = 0.02
sc.cycles.use_denoising = True
sc.cycles.max_bounces = 8
sc.cycles.use_animated_seed = False
sc.cycles.seed = 11
r.image_settings.media_type = "IMAGE"
r.image_settings.file_format = A.fmt
r.image_settings.color_mode = "RGB"
if A.fmt in ("WEBP", "JPEG"):
    r.image_settings.quality = 88
os.makedirs(A.out, exist_ok=True)

if A.frames:
    a, b = (int(v) for v in A.frames.split("-"))
    frames = range(a, b + 1)
else:
    frames = [STILLS[A.pose or "monitor"]]
ext = {"PNG": "png", "WEBP": "webp", "JPEG": "jpg"}[A.fmt]
for f in frames:
    pose_at(f)
    sc.frame_set(f)
    name = f"{A.variant}_{A.pose}.{ext}" if not A.frames else f"{A.variant}_{f:03d}.{ext}"
    r.filepath = os.path.join(A.out, name)
    bpy.ops.render.render(write_still=True)
    print("RENDER", r.filepath, flush=True)
