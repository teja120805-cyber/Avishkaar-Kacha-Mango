# usage: python shots.py -- SHOT OUTDIR [frame|start:end] [samples] [res_pct]
import bpy, sys, math, os, json
from mathutils import Vector, Euler
argv = sys.argv[sys.argv.index("--")+1:]
SHOT, OUT = argv[0], argv[1]
FR = argv[2] if len(argv) > 2 else "all"
SAMPLES = int(argv[3]) if len(argv) > 3 else 16
PCT = int(argv[4]) if len(argv) > 4 else 100
os.makedirs(OUT, exist_ok=True)
bpy.ops.wm.open_mainfile(filepath='/tmp/src/solarfleet_gateway_enclosure.blend')
scn = bpy.context.scene
CX, CY = 95.0, 47.5
BZ = 9.0  # board top
scn.render.engine = 'CYCLES'; scn.cycles.device = 'CPU'; scn.cycles.samples = SAMPLES
scn.cycles.use_denoising = True
scn.render.use_persistent_data = True
scn.cycles.use_adaptive_sampling = True; scn.cycles.adaptive_threshold = 0.05
scn.cycles.denoising_input_passes = 'RGB_ALBEDO_NORMAL'
scn.cycles.max_bounces = 3; scn.cycles.caustics_reflective = False; scn.cycles.caustics_refractive = False; scn.cycles.transparent_max_bounces = 4
scn.render.resolution_x, scn.render.resolution_y = 1920, 1080
scn.render.resolution_percentage = PCT
scn.render.fps = 24
scn.view_settings.view_transform = 'AgX'
scn.view_settings.look = 'AgX - Medium High Contrast'
scn.render.image_settings.file_format = 'JPEG'; scn.render.image_settings.quality = 92

base, lid = bpy.data.objects["Base"], bpy.data.objects["Lid"]
oled = [o for o in bpy.data.objects if o.name.startswith("OLED_")]
pcb_objs = list(bpy.data.collections["PCB_preview"].objects)

def mat_emit(name, col, strength):
    m = bpy.data.materials.new(name); m.use_nodes = True
    nt = m.node_tree; nt.nodes.clear()
    e = nt.nodes.new('ShaderNodeEmission'); o = nt.nodes.new('ShaderNodeOutputMaterial')
    e.inputs[0].default_value = (*col, 1); e.inputs[1].default_value = strength
    nt.links.new(e.outputs[0], o.inputs[0])
    m.cycles.emission_sampling = 'NONE'; return m, e

def mat_pbr(name, col, rough=0.5, metal=0.0):
    m = bpy.data.materials.new(name); m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*col, 1); b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal; return m

def world(col, strength):
    w = bpy.data.worlds.new("w"); scn.world = w; w.use_nodes = True
    bg = w.node_tree.nodes["Background"]; bg.inputs[0].default_value = (*col, 1); bg.inputs[1].default_value = strength

def area(name, loc, target, energy, size, col=(1,1,1)):
    ld = bpy.data.lights.new(name, 'AREA'); ld.energy = energy; ld.size = size; ld.color = col
    ob = bpy.data.objects.new(name, ld); scn.collection.objects.link(ob); ob.location = loc
    ob.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat('-Z', 'Y').to_euler(); return ob

cam_d = bpy.data.cameras.new("cam"); cam_d.lens = 50; cam_d.clip_start = 1; cam_d.clip_end = 1e6
cam = bpy.data.objects.new("cam", cam_d); scn.collection.objects.link(cam); scn.camera = cam

def aim_key(f, loc, target, lens=None):
    cam.location = loc
    cam.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat('-Z', 'Y').to_euler()
    cam.keyframe_insert("location", frame=f); cam.keyframe_insert("rotation_euler", frame=f)
    if lens: cam_d.lens = lens; cam_d.keyframe_insert("lens", frame=f)

def smooth(t): return t*t*(3-2*t)
def lerp(a, b, t): return tuple(x + (y-x)*t for x, y in zip(a, b))

def cam_path(f0, f1, p0, p1, t0, t1, l0=None, l1=None):
    for f in range(f0, f1+1):
        t = smooth((f-f0)/(f1-f0))
        aim_key(f, lerp(p0, p1, t), lerp(t0, t1, t), (l0 + (l1-l0)*t) if l0 else None)

def ground(col, z=-0.01, size=1e5):
    bpy.ops.mesh.primitive_plane_add(size=size, location=(CX, CY, z))
    g = bpy.context.active_object; g.data.materials.append(mat_pbr("ground", col, 0.7)); return g

def polyline_pos(pts, t):
    segs = [(Vector(a), Vector(b)) for a, b in zip(pts, pts[1:])]
    L = [ (b-a).length for a, b in segs ]; tot = sum(L); d = t*tot
    for (a, b), l in zip(segs, L):
        if d <= l: return a + (b-a)*(d/l if l else 0)
        d -= l
    return Vector(pts[-1])

def tube(name, pts, r, mat):
    cu = bpy.data.curves.new(name, 'CURVE'); cu.dimensions = '3D'; cu.bevel_depth = r; cu.bevel_resolution = 3
    sp = cu.splines.new('POLY'); sp.points.add(len(pts)-1)
    for p, c in zip(sp.points, pts): p.co = (*c, 1)
    ob = bpy.data.objects.new(name, cu); scn.collection.objects.link(ob); cu.materials.append(mat); return ob

def sphere(name, r, mat, loc=(0,0,0)):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=r, location=loc, segments=16, ring_count=8)
    o = bpy.context.active_object; o.name = name; o.data.materials.append(mat); return o

def pulses(prefix, pts, r, col, starts, dur, strength=30, hide_before=True):
    """one sphere per start frame travelling along pts over dur frames"""
    m, _ = mat_emit(prefix+"_m", col, strength)
    for i, s in enumerate(starts):
        o = sphere(f"{prefix}{i}", r, m)
        o.hide_render = True; o.keyframe_insert("hide_render", frame=s-1)
        for f in range(s, s+dur+1):
            o.location = polyline_pos(pts, (f-s)/dur); o.keyframe_insert("location", frame=f)
        o.hide_render = False; o.keyframe_insert("hide_render", frame=s)
        o.hide_render = True; o.keyframe_insert("hide_render", frame=s+dur+1)

def blink(name, loc, col, r, on_frames, strength=40):
    m, e = mat_emit(name+"_m", col, 0.0)
    sphere(name, r, m, loc)
    for f0, f1 in on_frames:
        e.inputs[1].default_value = 0.0; e.inputs[1].keyframe_insert("default_value", frame=f0-1)
        e.inputs[1].default_value = strength; e.inputs[1].keyframe_insert("default_value", frame=f0)
        e.inputs[1].keyframe_insert("default_value", frame=f1)
        e.inputs[1].default_value = 0.0; e.inputs[1].keyframe_insert("default_value", frame=f1+1)

def rings(prefix, center, col, starts, dur=30, rmax=60):
    for i, s in enumerate(starts):
        m, e = mat_emit(f"{prefix}{i}_m", col, 0)
        bpy.ops.mesh.primitive_torus_add(major_radius=1, minor_radius=0.025, location=center)
        o = bpy.context.active_object; o.name = f"{prefix}{i}"; o.data.materials.append(m)
        for f in range(s-1, s+dur+2):
            t = min(max((f-s)/dur, 0), 1)
            sc = 2 + rmax*t; o.scale = (sc, sc, sc); o.keyframe_insert("scale", frame=f)
            e.inputs[1].default_value = 0 if (f < s or f > s+dur) else 25*(1-t)
            e.inputs[1].keyframe_insert("default_value", frame=f)
            o.hide_render = (f < s or f > s+dur); o.keyframe_insert("hide_render", frame=f)

def set_linear_all():
    for a in bpy.data.actions:
        try:
            for fc in a.fcurves:
                for k in fc.keyframe_points: k.interpolation = 'LINEAR'
        except AttributeError:
            pass

proj = {}
def record_proj(name, loc):
    proj[name] = loc

# ---------------------------------------------------------------- shots
if SHOT == "roof":
    # scene in mm. Flat RCC rooftop, 2 rows x 5 panels on tilted racks, water tank, stair-room wall with inverter + gateway.
    world((0.55, 0.72, 0.95), 0.6); scn.view_settings.exposure = -1.3; scn.view_settings.look = "AgX - Base Contrast"
    ground((0.62, 0.6, 0.57))
    sun = bpy.data.lights.new("sun", 'SUN'); sun.energy = 3.5; sun.angle = math.radians(1.5)
    so = bpy.data.objects.new("sun", sun); scn.collection.objects.link(so)
    so.rotation_euler = Euler((math.radians(50), 0, math.radians(-120)))
    # panel material: blue cells with grid lines
    pm = bpy.data.materials.new("panel"); pm.use_nodes = True; nt = pm.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    br = nt.nodes.new('ShaderNodeTexBrick'); tc = nt.nodes.new('ShaderNodeTexCoord')
    br.inputs['Color1'].default_value = (0.02, 0.05, 0.16, 1); br.inputs['Color2'].default_value = (0.03, 0.06, 0.18, 1)
    br.inputs['Mortar'].default_value = (0.75, 0.78, 0.82, 1); br.inputs['Scale'].default_value = 1.0
    br.inputs['Mortar Size'].default_value = 0.025; br.offset = 0.0; br.squash = 1.0
    br.inputs['Brick Width'].default_value = 1.0; br.inputs['Row Height'].default_value = 1.0
    mp = nt.nodes.new('ShaderNodeMapping'); mp.inputs['Scale'].default_value = (6, 10, 1)
    nt.links.new(tc.outputs['UV'], mp.inputs[0]); nt.links.new(mp.outputs[0], br.inputs['Vector'])
    nt.links.new(br.outputs['Color'], bsdf.inputs['Base Color'])
    bsdf.inputs['Roughness'].default_value = 0.15
    frame_m = mat_pbr("alu", (0.75, 0.76, 0.78), 0.35, 0.9)
    rack_m = mat_pbr("rack", (0.5, 0.5, 0.52), 0.5, 0.7)
    PW, PH, tilt = 1000, 1700, math.radians(15)
    panels = []
    for row in range(2):
        for col in range(5):
            x = 1500 + col*1080; y = 2500 + row*2600
            bpy.ops.mesh.primitive_plane_add(size=1, location=(0, 0, 0))
            p = bpy.context.active_object; p.scale = (PW, PH, 1)
            p.rotation_euler = (tilt, 0, 0); p.location = (x, y, 600 + PH/2*math.sin(tilt))
            p.data.materials.append(pm); panels.append(p)
            bpy.ops.mesh.primitive_cube_add(size=1); fr = bpy.context.active_object
            fr.scale = (PW+30, PH+30, 35); fr.rotation_euler = (tilt, 0, 0)
            fr.location = (x, y, 600 + PH/2*math.sin(tilt) - 20); fr.data.materials.append(frame_m)
            for lx in (-380, 380):
                for ly, h in ((-PH/2*math.cos(tilt)+80, 420), (PH/2*math.cos(tilt)-80, 420 + PH*math.sin(tilt)*0.9)):
                    bpy.ops.mesh.primitive_cube_add(size=1); lg = bpy.context.active_object
                    lg.scale = (40, 40, h); lg.location = (x+lx, y+ly, h/2); lg.data.materials.append(rack_m)
    # water tank (black, ribbed look) casting shade onto one panel in front row
    tank_m = mat_pbr("tank", (0.02, 0.02, 0.02), 0.45)
    bpy.ops.mesh.primitive_cylinder_add(radius=650, depth=1500, vertices=48, location=(1500+4*1080+1600, 2500+400, 750+300))
    tank = bpy.context.active_object; tank.data.materials.append(tank_m)
    bpy.ops.mesh.primitive_cube_add(size=1); st = bpy.context.active_object
    st.scale = (1500, 1500, 300); st.location = (tank.location.x, tank.location.y, 150); st.data.materials.append(mat_pbr("plinth", (0.6, 0.58, 0.55), 0.8))
    # parapet walls
    wall_m = mat_pbr("wall", (0.86, 0.82, 0.74), 0.85)
    for loc, sc in (((4000, 0, 500), (11000, 230, 1000)), ((-1300, 4500, 500), (230, 9000, 1000)), ((4000, 9000, 500), (11000, 230, 1000))):
        bpy.ops.mesh.primitive_cube_add(size=1); w = bpy.context.active_object; w.scale = sc; w.location = loc; w.data.materials.append(wall_m)
    # stair-room wall (behind camera end position) with inverter + gateway
    bpy.ops.mesh.primitive_cube_add(size=1); sw = bpy.context.active_object
    sw.scale = (230, 3000, 2800); sw.location = (-600, 1800, 1400); sw.data.materials.append(wall_m)
    WX = -600 + 115  # wall face x
    inv_m = mat_pbr("inv", (0.92, 0.93, 0.94), 0.4)
    bpy.ops.mesh.primitive_cube_add(size=1); inv = bpy.context.active_object
    inv.scale = (180, 420, 520); inv.location = (WX+90, 1500, 1450); inv.data.materials.append(inv_m)
    # inverter display + label strip
    sm, _ = mat_emit("invscreen", (0.2, 0.8, 0.4), 3)
    bpy.ops.mesh.primitive_cube_add(size=1); scr = bpy.context.active_object
    scr.scale = (4, 120, 50); scr.location = (WX+181, 1500, 1580); scr.data.materials.append(sm)
    bm = mat_pbr("invband", (0.95, 0.45, 0.1), 0.5)
    bpy.ops.mesh.primitive_cube_add(size=1); band = bpy.context.active_object
    band.scale = (4, 420, 40); band.location = (WX+181, 1500, 1260); band.data.materials.append(bm)
    # gateway enclosure: rotate so lid faces +x (mounted on wall), place beside inverter
    gw = [base, lid] + oled
    for o in pcb_objs: o.hide_render = True
    par = bpy.data.objects.new("gw_root", None); scn.collection.objects.link(par)
    for o in gw: o.parent = par
    par.rotation_euler = (0, math.radians(90), 0)  # z(up) -> +x
    par.location = (WX, 1500 - 420/2 - 260 - CY*0 + 0, 1450 + 100)
    par.rotation_euler = Euler((math.radians(90), 0, math.radians(90)))
    par.location = (WX + 0, 1060, 1350)
    # cables: DC from array into inverter bottom, RS485 from inverter to gateway (orange)
    cab_m = mat_pbr("cable", (0.05, 0.05, 0.05), 0.6)
    tube("dc", [(1500, 2500-900, 40), (200, 1500, 40), (WX+60, 1500, 40), (WX+60, 1500, 1190)], 12, cab_m)
    rs_m = mat_pbr("rs485", (0.9, 0.45, 0.05), 0.5)
    gwc = par.matrix_world @ Vector((99, 0, 5))
    rs_pts = [(WX+90, 1420, 1190), (WX+90, 1420, 1120), (WX+60, gwc.y+10, 1120), (WX+60, gwc.y+10, gwc.z-5)]
    bpy.context.view_layer.update()
    gwc = par.matrix_world @ Vector((99, -2, 8))
    rs_pts = [(WX+90, 1330, 1190), (WX+90, 1330, 1150), (gwc.x, 1330, 1150), (gwc.x, gwc.y+0, 1150)]
    rs_pts = [(WX+70, 1360, 1190), (WX+70, 1360, gwc.z), (WX+70, gwc.y, gwc.z), (gwc.x, gwc.y, gwc.z)]
    tube("rs", rs_pts, 5, rs_m)
    # shade: tank shadow falls on panel (sun from the right-back); also a flagged hot module glow later
    N = 168; scn.frame_start, scn.frame_end = 1, N
    pulses("pk", [tuple(p) for p in rs_pts], 9, (1.0, 0.6, 0.1), list(range(100, 160, 12)), 14, 40)
    # camera: wide over array -> push to wall with inverter + gateway
    cam_path(1, N, (9500, -4200, 3600), (1500, 300, 1700), (4000, 3500, 600), (WX+50, 1300, 1380), 30, 38)
    record_proj("gateway", tuple(par.matrix_world @ Vector((CX, CY, 30))))
    record_proj("inverter", (WX+180, 1500, 1700))

elif SHOT in ("hero", "flow"):
    world((0.05, 0.065, 0.09), 1.0); scn.view_settings.exposure = 0.6
    g = ground((0.09, 0.1, 0.13))
    T = (CX, CY, 12)
    area("key", (CX - 180, CY - 260, 300), T, 1.2e5, 220)
    area("fill", (CX + 260, CY - 40, 140), T, 2.0e4, 220, (0.8, 0.9, 1.0))
    area("rim", (CX + 60, CY + 300, 180), T, 5e4, 180, (0.7, 0.85, 1.0))
    if SHOT == "hero":
        N = 192; scn.frame_start, scn.frame_end = 1, N
        # orbit 70 degrees while lid + OLED lift and slide away (frames 90-170)
        R, Hc = 380, 230
        for f in range(1, N+1):
            t = (f-1)/(N-1); a = math.radians(-125 + 55*smooth(t))
            loc = (CX + R*math.cos(a), CY + R*math.sin(a), Hc - 40*smooth(t))
            aim_key(f, loc, (CX, CY, 10 - 4*smooth(t)), 50)
        for o in [lid] + oled:
            z0 = o.location.z; x0 = o.location.x
            for f in range(1, N+1):
                t = smooth(min(max((f-80)/80, 0), 1))
                o.location.z = z0 + 160*t; o.location.x = x0 + 40*t
                o.keyframe_insert("location", frame=f)
        record_proj("board", (CX-30, CY, BZ+5))
    else:
        N = 264; scn.frame_start, scn.frame_end = 1, N
        for o in [lid] + oled: o.hide_render = True
        # signal path in board coords (KiCad pos -> board: x-100, 145+y)
        J3 = (99.1, 3.0, BZ+8); U8 = (110.3, 24.3, BZ+3); U6 = (94.0, 29.2, BZ+5); U5 = (89.6, 36.8, BZ+5)
        U4 = (100.0, 80.0, BZ+4); ANT = (100.0, 91.0, BZ+4)
        path = [J3, (99.1, 12, BZ+2.5), (110.3, 14, BZ+2.5), U8, (100, 26, BZ+3), U6, U5, (92, 55, BZ+3), (100, 66, BZ+3), U4]
        trace_m, trace_e = mat_emit("trace", (1.0, 0.55, 0.08), 0)
        tube("trace", path, 0.45, trace_m)
        trace_e.inputs[1].default_value = 0; trace_e.inputs[1].keyframe_insert("default_value", frame=30)
        trace_e.inputs[1].default_value = 4; trace_e.inputs[1].keyframe_insert("default_value", frame=60)
        pulses("p", path, 1.6, (1.0, 0.65, 0.15), list(range(40, 200, 14)), 40, 40)
        # inverter -> J3 wire stub coming in from outside the case
        wire_m = mat_pbr("wire", (0.9, 0.45, 0.05), 0.5)
        tube("wire", [(99.1, -60, BZ+6), (99.1, -5, BZ+6), (99.1, 3, BZ+6)], 2.2, wire_m)
        pulses("pw", [(99.1, -60, BZ+6), J3], 2.0, (1.0, 0.65, 0.15), list(range(26, 186, 14)), 14, 40)
        # LEDs: MODBUS yellow blinks per packet, WIFI blue blinks on uplink
        blink("led485", (29.7, 56.3, BZ+0.8), (1.0, 0.75, 0.1), 1.4, [(s+12, s+16) for s in range(40, 200, 14)])
        blink("ledwifi", (52.2, 63.0, BZ+0.8), (0.2, 0.5, 1.0), 1.4, [(s, s+5) for s in range(96, 260, 20)])
        blink("ledpwr", (12.4, 18.6, BZ+0.8), (0.2, 1.0, 0.3), 1.4, [(1, N)], 25)
        rings("ring", ANT, (0.2, 0.75, 1.0), list(range(110, 250, 22)), 30, 32)
        # camera: top-angled, slow push from J3 side toward ESP32
        cam_path(1, 120, (CX+30, CY-290, 270), (CX+40, CY-210, 220), (CX+10, CY-10, BZ), (CX+5, CY+5, BZ), 45, 45)
        cam_path(121, N, (CX+40, CY-210, 220), (CX+10, CY-170, 260), (CX+5, CY+5, BZ), (CX+5, CY+20, BZ+10), 45, 45)
        for k, v in dict(J3=J3, MAX485=U8, OPTO=U5, ESP32=(100, 82, BZ+3.2), ANT=ANT, LED485=(29.7, 56.3, BZ+1)).items():
            record_proj(k, v)

set_linear_all()
# write per-frame 2D projections of labelled points for the 2D overlay
from bpy_extras.object_utils import world_to_camera_view
pj = {}
for f in range(scn.frame_start, scn.frame_end+1):
    scn.frame_set(f)
    pj[f] = {k: list(world_to_camera_view(scn, cam, Vector(v)))[:2] for k, v in proj.items()}
json.dump(pj, open(os.path.join(OUT, "proj.json"), "w"))
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, f"{SHOT}.blend"))

if FR == "none": sys.exit(0)
if FR == "all": frames = range(scn.frame_start, scn.frame_end+1)
elif ":" in FR: a, b, *s = [int(x) for x in FR.split(":")]; frames = range(a, b+1, s[0] if s else 1)
else: frames = [int(x) for x in FR.split(",")]
for f in frames:
    scn.frame_set(f); scn.render.filepath = os.path.join(OUT, f"{f:04d}.jpg")
    bpy.ops.render.render(write_still=True)
    print("FRAME", f, flush=True)
