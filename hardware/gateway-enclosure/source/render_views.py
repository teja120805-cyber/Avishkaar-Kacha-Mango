"""Render preview images of the enclosure .blend (Cycles, CPU).
python render_views.py enclosure.blend out_dir
"""
import bpy, sys, math, os
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
BLEND, OUT = argv[0], argv[1]
SAMPLES = int(argv[2]) if len(argv) > 2 else 32
bpy.ops.wm.open_mainfile(filepath=BLEND)
scn = bpy.context.scene
H, ZS, CX, CY = scn["H"], scn["z_split"], scn["cx"], scn["cy"]

scn.render.engine = 'CYCLES'
scn.cycles.device = 'CPU'
scn.cycles.samples = SAMPLES
scn.cycles.use_denoising = True
scn.render.resolution_x, scn.render.resolution_y = 1600, 1000
scn.render.film_transparent = False
scn.view_settings.view_transform = 'AgX'

world = bpy.data.worlds.new("w"); scn.world = world
world.use_nodes = True
bg = world.node_tree.nodes["Background"]
bg.inputs[0].default_value = (0.93, 0.94, 0.96, 1); bg.inputs[1].default_value = 0.6

def light(name, loc, energy, size):
    ld = bpy.data.lights.new(name, 'AREA'); ld.energy = energy; ld.size = size
    ob = bpy.data.objects.new(name, ld); scn.collection.objects.link(ob)
    ob.location = loc
    d = Vector((CX, CY, 10)) - Vector(loc)
    ob.rotation_euler = d.to_track_quat('-Z', 'Y').to_euler()
light("key", (CX - 150, CY - 200, 260), 6e4, 200)
light("fill", (CX + 250, CY + 50, 120), 2e4, 200)
light("rim", (CX + 50, CY + 260, 200), 2.5e4, 150)

# ground plane
bpy.ops.mesh.primitive_plane_add(size=3000, location=(CX, CY, -0.01))
gp = bpy.context.active_object
gm = bpy.data.materials.new("ground"); gm.use_nodes = True
gm.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.85, 0.86, 0.88, 1)
gm.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.8
gp.data.materials.append(gm)

cam_d = bpy.data.cameras.new("cam"); cam_d.lens = 60
cam = bpy.data.objects.new("cam", cam_d); scn.collection.objects.link(cam); scn.camera = cam

base, lid = bpy.data.objects["Base"], bpy.data.objects["Lid"]
pcb = bpy.data.objects.get("PCB_rev_A") or bpy.data.objects.get("PCB")
pcb_objs = [o for o in bpy.data.collections["PCB_preview"].objects]

def aim(loc, target, lens=60, ortho=None):
    cam.location = loc
    cam.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat('-Z', 'Y').to_euler()
    if ortho:
        cam_d.type = 'ORTHO'; cam_d.ortho_scale = ortho
    else:
        cam_d.type = 'PERSP'; cam_d.lens = lens

def show(objs, on):
    for o in objs:
        o.hide_render = not on

def shot(name):
    scn.render.filepath = os.path.join(OUT, name)
    bpy.ops.render.render(write_still=True)
    print("WROTE", name)

T = (CX, CY, H * 0.45)
views = sys.argv[-1].split(",") if "--views" in sys.argv else ["hero", "back", "exploded", "open", "top"]

if "hero" in views:
    aim((CX - 250, CY - 320, 270), T, 55); shot("enclosure_hero.png")
if "back" in views:
    aim((CX + 280, CY + 300, 250), T, 55); shot("enclosure_back.png")
if "exploded" in views:
    lid.location.z += 45
    if pcb: pcb.location.z += 22
    for o in bpy.data.objects:
        if o.name.startswith("OLED_"): o.location.z += 45
    aim((CX - 300, CY - 360, 300), (CX, CY, H * 0.9), 50); shot("enclosure_exploded.png")
    lid.location.z -= 45
    if pcb: pcb.location.z -= 22
    for o in bpy.data.objects:
        if o.name.startswith("OLED_"): o.location.z -= 45
if "open" in views:
    oled = [o for o in bpy.data.objects if o.name.startswith("OLED_")]
    show([lid] + oled, False)
    aim((CX - 120, CY - 230, 250), (CX, CY, 8), 50); shot("enclosure_open_with_pcb.png")
    show([lid] + oled, True)
if "top" in views:
    aim((CX, CY, 400), (CX, CY, 0), ortho=215); shot("enclosure_top.png")
