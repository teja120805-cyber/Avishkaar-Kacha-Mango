# python plant.py -- OUTDIR [frames] [samples] [pct]
import bpy, sys, math, os, json
from mathutils import Vector, Euler
argv = sys.argv[sys.argv.index("--")+1:]
OUT = argv[0]; FR = argv[1] if len(argv) > 1 else "all"
SAMPLES = int(argv[2]) if len(argv) > 2 else 10; PCT = int(argv[3]) if len(argv) > 3 else 67
os.makedirs(OUT, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
scn = bpy.context.scene
scn.render.engine = 'CYCLES'; scn.cycles.device = 'CPU'; scn.cycles.samples = SAMPLES
scn.cycles.use_denoising = True; scn.render.use_persistent_data = True
scn.cycles.use_adaptive_sampling = True; scn.cycles.adaptive_threshold = 0.05
scn.cycles.max_bounces = 3
scn.render.resolution_x, scn.render.resolution_y = 1920, 1080; scn.render.resolution_percentage = PCT
scn.render.fps = 24; scn.view_settings.view_transform = 'AgX'; scn.view_settings.look = 'AgX - Base Contrast'
scn.view_settings.exposure = -0.3
scn.render.image_settings.file_format = 'JPEG'; scn.render.image_settings.quality = 92
N = 288; scn.frame_start, scn.frame_end = 1, N

# sky + sun
w = bpy.data.worlds.new("w"); scn.world = w; w.use_nodes = True; nt = w.node_tree
sky = nt.nodes.new('ShaderNodeTexSky')
try: sky.sky_type = 'NISHITA'
except Exception: pass
try:
    sky.sun_elevation = math.radians(40); sky.sun_rotation = math.radians(200)
except Exception: pass
nt.nodes['Background'].inputs[0].default_value = (0.45, 0.62, 0.9, 1); nt.nodes['Background'].inputs[1].default_value = 0.7
sun = bpy.data.lights.new("sun", 'SUN'); sun.energy = 4.0; sun.angle = math.radians(1)
so = bpy.data.objects.new("sun", sun); scn.collection.objects.link(so)
so.rotation_euler = Euler((math.radians(50), 0, math.radians(200-180+20)))

def pbr(name, col, rough=0.5, metal=0.0):
    m = bpy.data.materials.new(name); m.use_nodes = True; b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*col, 1); b.inputs["Roughness"].default_value = rough; b.inputs["Metallic"].default_value = metal
    return m

def panel_mat(name, tint=None, tint_strength=0.0):
    m = bpy.data.materials.new(name); m.use_nodes = True; nt = m.node_tree
    out = nt.nodes["Material Output"]; bsdf = nt.nodes["Principled BSDF"]
    br = nt.nodes.new('ShaderNodeTexBrick'); tc = nt.nodes.new('ShaderNodeTexCoord'); mp = nt.nodes.new('ShaderNodeMapping')
    br.inputs['Color1'].default_value = (0.015, 0.03, 0.10, 1); br.inputs['Color2'].default_value = (0.02, 0.04, 0.12, 1)
    br.inputs['Mortar'].default_value = (0.5, 0.55, 0.6, 1); br.inputs['Mortar Size'].default_value = 0.03
    br.offset = 0; br.inputs['Brick Width'].default_value = 1; br.inputs['Row Height'].default_value = 1
    mp.inputs['Scale'].default_value = (6, 12, 1)
    nt.links.new(tc.outputs['UV'], mp.inputs[0]); nt.links.new(mp.outputs[0], br.inputs['Vector'])
    nt.links.new(br.outputs['Color'], bsdf.inputs['Base Color']); bsdf.inputs['Roughness'].default_value = 0.35
    try: bsdf.inputs['Specular IOR Level'].default_value = 0.25
    except KeyError: pass
    if tint is None: return m, None
    em = nt.nodes.new('ShaderNodeEmission'); em.inputs[0].default_value = (*tint, 1); em.inputs[1].default_value = tint_strength
    mix = nt.nodes.new('ShaderNodeMixShader'); mix.inputs[0].default_value = 0
    nt.links.new(bsdf.outputs[0], mix.inputs[1]); nt.links.new(em.outputs[0], mix.inputs[2]); nt.links.new(mix.outputs[0], out.inputs[0])
    m.cycles.emission_sampling = 'NONE'
    return m, mix

def key(sock, f, v):
    sock.default_value = v; sock.keyframe_insert("default_value", frame=f)

normal_m, _ = panel_mat("panel")
str_m, str_mix = panel_mat("panel_string", (1.0, 0.3, 0.0), 0.9)
bad_m, bad_mix = panel_mat("panel_bad", (1.0, 0.0, 0.0), 1.3)
frame_m = pbr("alu", (0.8, 0.8, 0.82), 0.35, 0.9); rack_m = pbr("rack", (0.55, 0.56, 0.58), 0.45, 0.8)
inv_m = pbr("inv", (0.9, 0.9, 0.92), 0.4)

# ground
bpy.ops.mesh.primitive_plane_add(size=2000); g = bpy.context.active_object
gm = pbr("soil", (0.30, 0.23, 0.15), 0.95); g.data.materials.append(gm)
# panel mesh (shared)
bpy.ops.mesh.primitive_plane_add(size=1); pm = bpy.context.active_object.data; bpy.data.objects.remove(bpy.context.active_object)
bpy.ops.mesh.primitive_cube_add(size=1); fm = bpy.context.active_object.data; bpy.data.objects.remove(bpy.context.active_object)

PW, PH, TILT = 1.13, 2.28, math.radians(20)
ROWS, PER_STRING, STRINGS = 8, 12, 2
ROW_GAP = 6.0; GAP = 0.03
BAD_ROW, BAD_STR, BAD_IDX = 2, 1, 6
bad_loc = None; str_pts = []
for r in range(ROWS):
    y = r*ROW_GAP
    for s in range(STRINGS):
        for i in range(PER_STRING):
            x = (s*PER_STRING + i)*(PW+GAP) + s*0.8
            z = 1.0 + PH/2*math.sin(TILT)
            o = bpy.data.objects.new(f"p{r}_{s}_{i}", pm); scn.collection.objects.link(o)
            o.scale = (PW, PH, 1); o.rotation_euler = (TILT, 0, 0); o.location = (x, y, z)
            is_str = (r == BAD_ROW and s == BAD_STR)
            o.data = pm
            o.material_slots  # ensure
            if is_str:
                me = pm.copy(); o.data = me
                me.materials.clear(); me.materials.append(bad_m if i == BAD_IDX else str_m)
                str_pts.append((x, y, z))
                if i == BAD_IDX: bad_loc = (x, y, z)
            else:
                if not pm.materials: pm.materials.append(normal_m)
            fo = bpy.data.objects.new(f"f{r}_{s}_{i}", fm); scn.collection.objects.link(fo)
            fo.scale = (PW+0.02, PH+0.02, 0.035); fo.rotation_euler = (TILT, 0, 0); fo.location = (x, y, z-0.025)
        # posts + rail per string
        x0 = s*PER_STRING*(PW+GAP) + s*0.8; x1 = x0 + (PER_STRING-1)*(PW+GAP)
        for xx in [x0 + k*(x1-x0)/4 for k in range(5)]:
            for dy, h in ((-PH/2*math.cos(TILT)+0.2, 0.75), (PH/2*math.cos(TILT)-0.2, 0.75+PH*math.sin(TILT)*0.85)):
                po = bpy.data.objects.new("post", fm); scn.collection.objects.link(po)
                po.scale = (0.06, 0.06, h); po.location = (xx, y+dy, h/2); po.data.materials.append(rack_m) if not fm.materials else None
        # string inverter on a post at the row end
        ix = x1 + 1.6 if s == 1 else x0 - 1.6
        io = bpy.data.objects.new(f"inv{r}_{s}", fm); scn.collection.objects.link(io)
        io.scale = (0.55, 0.25, 0.7); io.location = (ix, y, 1.2)
        me = fm.copy(); io.data = me; me.materials.clear(); me.materials.append(inv_m)
        if r == BAD_ROW and s == BAD_STR: inv_loc = (ix, y, 1.6)
if not fm.materials: fm.materials.append(frame_m)

# animation: bad panel pulses red from f70, string lights orange from f150
for f, v in ((1, 0), (68, 0), (78, 1), (92, 0.55), (104, 1), (118, 0.55), (130, 1), (N, 1)):
    key(bad_mix.inputs[0], f, v)
for f, v in ((1, 0), (148, 0), (165, 0.6), (N, 0.6)):
    key(str_mix.inputs[0], f, v)
# glowing outline around the string
em = bpy.data.materials.new("outline"); em.use_nodes = True; ent = em.node_tree; ent.nodes.clear()
e = ent.nodes.new('ShaderNodeEmission'); o_ = ent.nodes.new('ShaderNodeOutputMaterial'); ent.links.new(e.outputs[0], o_.inputs[0])
e.inputs[0].default_value = (1.0, 0.35, 0.05, 1); em.cycles.emission_sampling = 'NONE'
key(e.inputs[1], 1, 0); key(e.inputs[1], 150, 0); key(e.inputs[1], 168, 6); key(e.inputs[1], N, 6)
xs = [p[0] for p in str_pts]; ys = BAD_ROW*ROW_GAP
cu = bpy.data.curves.new("ol", 'CURVE'); cu.dimensions = '3D'; cu.bevel_depth = 0.04
sp = cu.splines.new('POLY'); hw = PW/2+0.15; hh = PH/2+0.15; c, s_ = math.cos(TILT), math.sin(TILT)
zc = 1.0 + PH/2*s_ + 0.08
corners = [(min(xs)-hw, ys-hh*c, zc-hh*s_), (max(xs)+hw, ys-hh*c, zc-hh*s_), (max(xs)+hw, ys+hh*c, zc+hh*s_), (min(xs)-hw, ys+hh*c, zc+hh*s_), (min(xs)-hw, ys-hh*c, zc-hh*s_)]
sp.points.add(len(corners)-1)
for p, co in zip(sp.points, corners): p.co = (*co, 1)
ol = bpy.data.objects.new("outline", cu); scn.collection.objects.link(ol); cu.materials.append(em)
ol.hide_render = True; ol.keyframe_insert("hide_render", frame=1); ol.keyframe_insert("hide_render", frame=150)
ol.hide_render = False; ol.keyframe_insert("hide_render", frame=151)

for a in bpy.data.actions:
    try:
        for fc in a.fcurves:
            for k in fc.keyframe_points: k.interpolation = 'BEZIER'
    except AttributeError: pass

# camera: high aerial -> descend toward the bad string
cam_d = bpy.data.cameras.new("cam"); cam_d.lens = 32; cam_d.clip_end = 5000
cam = bpy.data.objects.new("cam", cam_d); scn.collection.objects.link(cam); scn.camera = cam
plant_c = (12*(PW+GAP)+0.4, (ROWS-1)*ROW_GAP/2, 1.0)
str_c = ((min(xs)+max(xs))/2, ys, 1.3)
def sm(t): t = min(max(t, 0), 1); return t*t*(3-2*t)
def lerp(a, b, t): return tuple(x+(y-x)*t for x, y in zip(a, b))
P0 = (plant_c[0]-40, plant_c[1]-48, 32); P1 = (str_c[0]-3, str_c[1]-17, 9.0)
for f in range(1, N+1):
    t = sm((f-1)/(N-1))
    cam.location = lerp(P0, P1, t)
    tgt = lerp(plant_c, str_c, sm((f-1)/(N*0.8)))
    cam.rotation_euler = (Vector(tgt)-cam.location).to_track_quat('-Z', 'Y').to_euler()
    cam.keyframe_insert("location", frame=f); cam.keyframe_insert("rotation_euler", frame=f)

from bpy_extras.object_utils import world_to_camera_view
proj = dict(BAD=bad_loc, STRING=(str_c[0], ys+PH/2*c+0.3, zc+hh*s_+0.2), INV=inv_loc)
pj = {}
for f in range(1, N+1):
    scn.frame_set(f); pj[f] = {k: list(world_to_camera_view(scn, cam, Vector(v)))[:2] for k, v in proj.items()}
json.dump(pj, open(os.path.join(OUT, "proj.json"), "w"))
if FR == "none": sys.exit(0)
frames = range(1, N+1) if FR == "all" else [int(x) for x in FR.split(",")]
for f in frames:
    scn.frame_set(f); scn.render.filepath = os.path.join(OUT, f"{f:04d}.jpg"); bpy.ops.render.render(write_still=True); print("FRAME", f, flush=True)
