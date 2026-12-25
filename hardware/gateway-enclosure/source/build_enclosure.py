"""
SolarFleet Modbus Gateway - parametric enclosure for Blender 5.x

Run inside Blender:   blender -b -P build_enclosure.py -- layout.json out_dir [board.glb]
or with the bpy module: python build_enclosure.py layout.json out_dir [board.glb]

Everything is driven by layout.json (board size, mounting holes, connector
positions) and the PARAMS block below, so moving a connector on the PCB only
needs an edit to the JSON and a re-run.

Units: millimetres (scene unit scale 0.001, so STL exports are in mm).
"""
import bpy, bmesh, json, math, os, sys
from mathutils import Vector

# --------------------------------------------------------------------------- params
PARAMS = dict(
    wall=2.5,            # side wall thickness
    floor=2.5,           # base floor thickness
    roof=2.5,            # lid top thickness
    gap=1.0,             # PCB edge to inner wall clearance
    standoff_h=5.0,      # PCB underside clearance (THT leads stick out 1.9 mm)
    standoff_d=7.0,
    screw_d=3.4,         # M3 clearance through base + standoff + PCB
    insert_d=4.0,        # M3 heat-set insert hole in lid posts
    head_d=6.2,          # counterbore for M3 screw head under base
    head_depth=3.0,
    corner_r=4.0,        # outer corner radius
    split_above_pcb=14.5,  # base/lid split, height above PCB top (screw terminals are 13.8)
    lip_h=3.0, lip_t=1.2, lip_clear=0.25,
    top_clear=1.0,       # tallest component to lid underside
    cut_clear=0.5,       # clearance around connector cutouts
    led_hole=3.2, lightpipe_od=5.6,
    pin_hole=2.2, pin_guide_od=4.4,   # paper-clip access for RESET / BOOT
    vent_w=2.0, vent_len=14.0, vent_pitch=5.0,
    ear_len=12.0, ear_t=3.0, ear_slot_w=4.5, ear_slot_l=9.0,
    text_depth=0.6,
)

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
LAYOUT = argv[0] if len(argv) > 0 else os.path.join(os.path.dirname(__file__), "layout.json")
OUT = argv[1] if len(argv) > 1 else os.path.dirname(os.path.abspath(LAYOUT))
BOARD_GLB = argv[2] if len(argv) > 2 else None
with open(LAYOUT) as f:
    L = json.load(f)
P = PARAMS
B = L["board"]

# --------------------------------------------------------------------------- derived geometry
z_pcb_bot = P["floor"] + P["standoff_h"]
z_pcb_top = z_pcb_bot + B["t"]
z_in_top = z_pcb_top + L["max_component_height"] + P["top_clear"]
H = z_in_top + P["roof"]
z_split = z_pcb_top + P["split_above_pcb"]
ix0, iy0 = -P["gap"], -P["gap"]
ix1, iy1 = max(B["w"], L.get("bay", {}).get("x1", 0)) + P["gap"], B["h"] + P["gap"]
BAY_POSTS = L.get("bay_posts", [])
ox0, oy0, ox1, oy1 = ix0 - P["wall"], iy0 - P["wall"], ix1 + P["wall"], iy1 + P["wall"]
cx, cy = (ox0 + ox1) / 2, (oy0 + oy1) / 2
OW, OH = ox1 - ox0, oy1 - oy0
r_out = P["corner_r"]
r_in = max(0.5, r_out - P["wall"])

# --------------------------------------------------------------------------- scene
bpy.ops.wm.read_factory_settings(use_empty=True)
scn = bpy.context.scene
scn.unit_settings.system = 'METRIC'
scn.unit_settings.scale_length = 0.001
scn.unit_settings.length_unit = 'MILLIMETERS'

def coll(name):
    c = bpy.data.collections.new(name)
    scn.collection.children.link(c)
    return c

C_PARTS, C_CUT, C_PCB = coll("Enclosure"), coll("Cutters"), coll("PCB_preview")

def new_obj(name, bm, c):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me); bm.free()
    ob = bpy.data.objects.new(name, me)
    c.objects.link(ob)
    return ob

def box(name, x0, y0, z0, x1, y1, z1, c=None):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co = Vector(((x0 + x1) / 2 + v.co.x * (x1 - x0),
                       (y0 + y1) / 2 + v.co.y * (y1 - y0),
                       (z0 + z1) / 2 + v.co.z * (z1 - z0)))
    return new_obj(name, bm, c or C_CUT)

def cyl(name, x, y, z0, z1, d, c=None, axis='Z', segs=48):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=segs, radius1=d / 2, radius2=d / 2, depth=1.0)
    for v in bm.verts:
        v.co.z = v.co.z + 0.5
    ob = new_obj(name, bm, c or C_CUT)
    L_ = z1 - z0
    if axis == 'Z':
        ob.scale = (1, 1, L_); ob.location = (x, y, z0)
    elif axis == 'X':   # x,y,z0..z1 -> here z0/z1 are x0/x1 and (x,y) is (y,z)
        ob.rotation_euler = (0, math.pi / 2, 0); ob.scale = (1, 1, L_); ob.location = (z0, x, y)
    elif axis == 'Y':
        ob.rotation_euler = (-math.pi / 2, 0, 0); ob.scale = (1, 1, L_); ob.location = (x, z0, y)
    bake(ob)
    return ob

def rrect_prism(name, x0, y0, x1, y1, r, z0, z1, c=None, segs=10):
    r = min(r, (x1 - x0) / 2 - 1e-3, (y1 - y0) / 2 - 1e-3)
    pts = []
    for (ccx, ccy, a0) in ((x1 - r, y1 - r, 0), (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180), (x1 - r, y0 + r, 270)):
        for i in range(segs + 1):
            a = math.radians(a0 + 90 * i / segs)
            pts.append((ccx + r * math.cos(a), ccy + r * math.sin(a)))
    bm = bmesh.new()
    bot = [bm.verts.new((p[0], p[1], z0)) for p in pts]
    top = [bm.verts.new((p[0], p[1], z1)) for p in pts]
    bm.faces.new(list(reversed(bot)))
    bm.faces.new(top)
    n = len(pts)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((bot[i], bot[j], top[j], top[i]))
    return new_obj(name, bm, c or C_CUT)

def bake(ob):
    """Apply object transform (location/rotation/scale) into the mesh."""
    from mathutils import Matrix
    m = Matrix.LocRotScale(Vector(ob.location), ob.rotation_euler.to_matrix().to_4x4().to_quaternion(), Vector(ob.scale))
    ob.data.transform(m)
    ob.location = (0, 0, 0); ob.rotation_euler = (0, 0, 0); ob.scale = (1, 1, 1)

SOLVER = 'MANIFOLD' if 'MANIFOLD' in bpy.types.BooleanModifier.bl_rna.properties['solver'].enum_items.keys() else 'EXACT'

def boolean(target, cutters, op='DIFFERENCE'):
    if not isinstance(cutters, (list, tuple)):
        cutters = [cutters]
    if not cutters:
        return target
    tmp = bpy.data.collections.new("tmp_bool")
    for c in cutters:
        tmp.objects.link(c)
    m = target.modifiers.new("b", 'BOOLEAN')
    m.operation = op
    m.operand_type = 'COLLECTION'
    m.collection = tmp
    m.solver = SOLVER
    if hasattr(m, 'material_mode'):
        m.material_mode = 'TRANSFER'
    dg = bpy.context.evaluated_depsgraph_get()
    ev = target.evaluated_get(dg)
    me = bpy.data.meshes.new_from_object(ev)
    old = target.data
    target.modifiers.remove(m)
    target.data = me
    bpy.data.meshes.remove(old)
    bpy.data.collections.remove(tmp)
    return target

def remove(objs):
    for o in objs:
        bpy.data.objects.remove(o, do_unlink=True)

def text_mesh(s, x, y, z, size, depth, align='CENTER', c=None):
    cu = bpy.data.curves.new("txt", 'FONT')
    cu.body = s
    cu.size = size
    cu.align_x = align
    cu.align_y = 'CENTER'
    cu.extrude = depth / 2
    ob = bpy.data.objects.new("txt_" + s, cu)
    (c or C_CUT).objects.link(ob)
    ob.location = (x, y, z)
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    mo = bpy.data.objects.new("txt_" + s, me)
    (c or C_CUT).objects.link(mo)
    mo.location = ob.location
    bpy.data.objects.remove(ob, do_unlink=True)
    bpy.data.curves.remove(cu)
    bake(mo)
    # merge overlapping verts so the boolean gets a clean solid
    bm = bmesh.new(); bm.from_mesh(mo.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-4)
    bm.to_mesh(mo.data); bm.free()
    mo.data.materials.append(M_ACCENT)
    return mo

# --------------------------------------------------------------------------- side cutters
def side_cutter(cn):
    """Return cutter objects for an edge connector, in board coordinates."""
    s, pos = cn["side"], cn["pos"]
    cc = P["cut_clear"]
    zb = z_pcb_top + cn.get("z0", 0.0)
    zt = zb + cn["h"]
    out = []
    if cn.get("circle"):
        d = cn["w"] + 2 * cc if not cn.get("closed") else cn["w"]
        zc = (zb + zt) / 2
        if s in "EW":
            x0 = ox0 - 1 if s == "W" else ix1 - 4
            x1 = ix0 + 4 if s == "W" else ox1 + 1
            out.append(cyl(cn["name"], pos, zc, x0, x1, d, axis='X'))
        else:
            y0 = oy0 - 1 if s == "S" else iy1 - 4
            y1 = iy0 + 4 if s == "S" else oy1 + 1
            out.append(cyl(cn["name"], pos, zc, y0, y1, d, axis='Y'))
        return out
    a0, a1 = pos - cn["w"] / 2 - cc, pos + cn["w"] / 2 + cc
    z0, z1 = zb - cc, zt + cc
    if cn.get("notch"):
        # Notch must open onto the split line so PCB drops into the base
        # and the lid slides down over parts that stick out.
        if z1 < z_split:
            z1 = z_split + 0.01
        if z0 > z_split:
            z0 = z_split - 0.01
    z0 = max(z0, z_pcb_bot - 0.2)
    if s == "W": out.append(box(cn["name"], ox0 - 1, a0, z0, ix0 + 4, a1, z1))
    if s == "E": out.append(box(cn["name"], ix1 - 4, a0, z0, ox1 + 1, a1, z1))
    if s == "S": out.append(box(cn["name"], a0, oy0 - 1, z0, a1, iy0 + 4, z1))
    if s == "N": out.append(box(cn["name"], a0, iy1 - 4, z0, a1, oy1 + 1, z1))
    return out

# --------------------------------------------------------------------------- materials
def mat(name, rgba, rough=0.5, metal=0.0, alpha=1.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = m.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = rgba
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metal
    if alpha < 1.0:
        bsdf.inputs["Alpha"].default_value = alpha
    return m

M_BASE = mat("Enclosure_dark", (0.06, 0.07, 0.08, 1), 0.55)
M_LID = mat("Enclosure_light", (0.78, 0.80, 0.82, 1), 0.45)
M_PCB = mat("PCB_green", (0.02, 0.22, 0.08, 1), 0.35)
M_COMP = mat("Component", (0.04, 0.04, 0.045, 1), 0.4)
M_METAL = mat("Metal", (0.75, 0.75, 0.75, 1), 0.25, 1.0)
M_TERM = mat("Terminal_green", (0.05, 0.45, 0.12, 1), 0.4)
M_BLUE = mat("Module_blue", (0.03, 0.10, 0.35, 1), 0.4)
M_ACCENT = mat("Accent_orange", (0.95, 0.42, 0.04, 1), 0.4)

# --------------------------------------------------------------------------- build shell
outer = rrect_prism("shell", ox0, oy0, ox1, oy1, r_out, 0, H, C_PARTS)
outer.data.materials.append(M_BASE)
inner = rrect_prism("cavity", ix0, iy0, ix1, iy1, r_in, P["floor"], z_in_top)
boolean(outer, inner); remove([inner])

# side cutouts for every edge connector
cutters = []
for cn in L["edge_connectors"]:
    cutters += side_cutter(cn)
# ventilation slots on the short (E/W) walls of the lid, skipping connectors
vz0, vz1 = z_split + P["lip_h"] + 2.0, z_in_top - 2.0
for side in "EW":
    blocked = [(c["pos"] - c["w"] / 2 - 4, c["pos"] + c["w"] / 2 + 4) for c in L["edge_connectors"] if c["side"] == side]
    y = iy0 + 8
    while y + P["vent_w"] < iy1 - 8:
        if not any(b0 < y + P["vent_w"] and y < b1 for b0, b1 in blocked) and vz1 - vz0 > 3:
            if side == "W": cutters.append(box("vent", ox0 - 1, y, vz0, ix0 + 1, y + P["vent_w"], vz1))
            else:           cutters.append(box("vent", ix1 - 1, y, vz0, ox1 + 1, y + P["vent_w"], vz1))
        y += P["vent_pitch"]
boolean(outer, cutters); remove(cutters)

# --------------------------------------------------------------------------- split into base and lid
base = outer
lid = outer.copy(); lid.data = outer.data.copy(); lid.name = "Lid"; C_PARTS.objects.link(lid)
lid.data.materials[0] = M_LID
base.name = "Base"
big = 1000
kb = box("keep_base", -big, -big, -1, big, big, z_split)
boolean(base, kb, 'INTERSECT'); remove([kb])
kl = box("keep_lid", -big, -big, z_split, big, big, H + 1)
boolean(lid, kl, 'INTERSECT'); remove([kl])

# --------------------------------------------------------------------------- base details
adds = []
for (hx, hy) in L["mount_holes"]:
    adds.append(cyl("standoff", hx, hy, P["floor"] - 0.1, z_pcb_bot, P["standoff_d"], C_CUT))
    # gusset ring to stiffen standoff
    adds.append(cyl("standoff_foot", hx, hy, P["floor"] - 0.1, P["floor"] + 1.5, P["standoff_d"] + 2.4, C_CUT))
for (hx, hy) in BAY_POSTS:   # no PCB here, so the pillar replaces the board thickness
    adds.append(cyl("bay_post", hx, hy, P["floor"] - 0.1, z_pcb_top, P["standoff_d"], C_CUT))
    adds.append(cyl("bay_post_foot", hx, hy, P["floor"] - 0.1, P["floor"] + 1.5, P["standoff_d"] + 2.4, C_CUT))
# cradles for the plug-in modules in the side bay: 4 corner posts the module rests on,
# each with an L-shaped fence that locates the corner (outline already includes slack)
for m in L.get("bay_modules", []):
    ph, f = m.get("post_h", 4.0), 1.6
    for (xc, sx) in ((m["x0"], -1), (m["x1"], 1)):
        for (yc, sy) in ((m["y0"], -1), (m["y1"], 1)):
            xa, xb = sorted((xc - sx * 5, xc + sx * f)); ya, yb = sorted((yc - sy * 5, yc + sy * f))
            xa, xb = max(xa, ix0 + 0.01), min(xb, ix1 - 0.01); ya, yb = max(ya, iy0 + 0.01), min(yb, iy1 - 0.01)
            adds.append(box("cradle_post", xa, ya, P["floor"] - 0.1, xb, yb, P["floor"] + ph))
            fx = sorted((xc, xc + sx * f)); fy = sorted((yc, yc + sy * f))
            adds.append(box("fence_x", max(xa, ix0 + 0.01), fy[0] if (yc + sy * f) <= iy1 and (yc + sy * f) >= iy0 else ya, P["floor"] + ph - 0.1, min(xb, ix1 - 0.01), fy[1], P["floor"] + ph + 3))
            adds.append(box("fence_y", fx[0], max(ya, iy0 + 0.01), P["floor"] + ph - 0.1, fx[1], min(yb, iy1 - 0.01), P["floor"] + ph + 3))
# wall-mount ears on the E and W ends
for side in "EW":
    if side == "W": e = box("ear", ox0 - P["ear_len"], cy - 15, 0, ox0 + 1, cy + 15, P["ear_t"])
    else:           e = box("ear", ox1 - 1, cy - 15, 0, ox1 + P["ear_len"], cy + 15, P["ear_t"])
    adds.append(e)
# DIN-rail clip mount: two ribs on the underside spaced for a 35 mm rail clip
boolean(base, adds, 'UNION'); remove(adds)

cuts = []
for (hx, hy) in L["mount_holes"]:
    cuts.append(cyl("screw", hx, hy, -1, z_pcb_bot + 1, P["screw_d"]))
    cuts.append(cyl("head", hx, hy, -1, P["head_depth"], P["head_d"]))
for (hx, hy) in BAY_POSTS:
    cuts.append(cyl("screw", hx, hy, -1, z_pcb_top + 1, P["screw_d"]))
    cuts.append(cyl("head", hx, hy, -1, P["head_depth"], P["head_d"]))
for side in "EW":
    xc = ox0 - P["ear_len"] / 2 if side == "W" else ox1 + P["ear_len"] / 2
    cuts.append(box("ear_slot", xc - P["ear_slot_w"] / 2, cy - P["ear_slot_l"] / 2, -1, xc + P["ear_slot_w"] / 2, cy + P["ear_slot_l"] / 2, P["ear_t"] + 1))
    cuts.append(cyl("ear_slot_end", xc, cy + P["ear_slot_l"] / 2, -1, P["ear_t"] + 1, 8.0))  # keyhole
# floor vents under the board centre
for i in range(8):
    x = 35 + i * 8
    cuts.append(box("fvent", x, 30, -1, x + 2.5, 65, P["floor"] + 0.5))
if "bay" in L:   # under the modules too
    x = B["w"] + 8
    while x < L["bay"]["x1"] - 8:
        cuts.append(box("fvent", x, 50, -1, x + 2.5, 56, P["floor"] + 0.5)); x += 6
# DIN clip screw holes (M4, 2 x on 25 mm pitch at centre)
for dx in (-12.5, 12.5):
    cuts.append(cyl("din", cx + dx, cy - 22, -1, P["floor"] + 0.5, 4.2))
boolean(base, cuts); remove(cuts)

# --------------------------------------------------------------------------- lid details
adds = []
# locating lip that drops inside the base wall
lo = rrect_prism("lip_o", ix0 + P["lip_clear"], iy0 + P["lip_clear"], ix1 - P["lip_clear"], iy1 - P["lip_clear"],
                 max(0.5, r_in - P["lip_clear"]), z_split - P["lip_h"], z_split + 0.1)
li = rrect_prism("lip_i", ix0 + P["lip_clear"] + P["lip_t"], iy0 + P["lip_clear"] + P["lip_t"],
                 ix1 - P["lip_clear"] - P["lip_t"], iy1 - P["lip_clear"] - P["lip_t"],
                 max(0.3, r_in - P["lip_clear"] - P["lip_t"]), z_split - P["lip_h"] - 1, z_split + 1)
boolean(lo, li); remove([li])
lip_cuts = []
for cn in L["edge_connectors"]:
    lip_cuts += side_cutter(cn)
boolean(lo, lip_cuts); remove(lip_cuts)
adds.append(lo)
# clamping posts: come down to the PCB top at each mounting hole
for (hx, hy) in L["mount_holes"] + BAY_POSTS:
    adds.append(cyl("post", hx, hy, z_pcb_top + 0.2, z_in_top + 0.1, P["standoff_d"]))
# light pipes for status LEDs, buttons pins
for tf in L["top_features"]:
    if tf["type"] == "led":
        adds.append(cyl("pipe", tf["x"], tf["y"], z_pcb_top + 2.0, z_in_top + 0.1, tf.get("pipe_od", P["lightpipe_od"])))
    if tf["type"] == "pinhole":
        adds.append(cyl("pin_guide", tf["x"], tf["y"], z_pcb_top + tf.get("btn_top", 1.5) + 2.0, z_in_top + 0.1, P["pin_guide_od"]))
    if tf["type"] == "window" and tf.get("lid_mount"):
        # four short M2 bosses: module PCB screws to them with its glass pressed into the window
        hp = tf.get("hole_pitch", 23.0) / 2
        for dx in (-hp, hp):
            for dy in (-hp, hp):
                adds.append(cyl("oled_boss", tf["x"] + dx, tf["y"] + dy, z_in_top - 1.8, z_in_top + 0.1, 4.5))
    elif tf["type"] == "window":
        # bezel frame that holds the OLED glass down
        adds.append(box("bezel", tf["x"] - tf["w"] / 2 - 3, tf["y"] - tf["h"] / 2 - 3, z_pcb_top + tf.get("module_top", 12) + 0.5,
                        tf["x"] + tf["w"] / 2 + 3, tf["y"] + tf["h"] / 2 + 3, z_in_top + 0.1))
boolean(lid, adds, 'UNION'); remove(adds)

# pins under the flexible button tabs (added after slots are cut so they hang from the tab)
cuts = []
for (hx, hy) in L["mount_holes"] + BAY_POSTS:
    cuts.append(cyl("insert", hx, hy, z_pcb_top, z_pcb_top + 8, P["insert_d"]))
rv = L.get("roof_vents")
if rv:
    x = rv["x0"]
    while x + rv["w"] <= rv["x1"]:
        cuts.append(box("roof_vent", x, rv["y0"], z_in_top - 1, x + rv["w"], rv["y1"], H + 1)); x += rv["pitch"]
for tf in L["top_features"]:
    t = tf["type"]
    if t == "led":
        cuts.append(cyl("led", tf["x"], tf["y"], z_pcb_top, H + 1, P["led_hole"]))
    elif t == "window":
        if tf.get("lid_mount"):
            hp = tf.get("hole_pitch", 23.0) / 2
            for dx in (-hp, hp):
                for dy in (-hp, hp):
                    cuts.append(cyl("oled_m2", tf["x"] + dx, tf["y"] + dy, z_in_top - 2.5, z_in_top + 0.6, 1.8))
        cuts.append(box("win", tf["x"] - tf["w"] / 2, tf["y"] - tf["h"] / 2, z_pcb_top, tf["x"] + tf["w"] / 2, tf["y"] + tf["h"] / 2, H + 1))
        # 1 mm recess for a clear acrylic cover
        cuts.append(box("win_rec", tf["x"] - tf["w"] / 2 - 2, tf["y"] - tf["h"] / 2 - 2, H - 1.0, tf["x"] + tf["w"] / 2 + 2, tf["y"] + tf["h"] / 2 + 2, H + 1))
    elif t == "pinhole":
        cuts.append(cyl("pin", tf["x"], tf["y"], z_pcb_top, H + 1, P["pin_hole"]))
        cuts.append(cyl("pin_cs", tf["x"], tf["y"], H - 0.8, H + 1, P["pin_hole"] + 1.6))
boolean(lid, cuts); remove(cuts)
# terminal screw access slots in the lid roof, above each screw terminal
cuts = []
for cn in L["edge_connectors"]:
    if not cn.get("terminal"):
        continue
    a0, a1 = cn["pos"] - cn["w"] / 2, cn["pos"] + cn["w"] / 2
    s = cn["side"]
    d0, d1 = 3.0, 9.6   # screw row is 6.3 mm in from the board edge
    if s == "N": cuts.append(box("tslot", a0, B["h"] - d1, z_in_top - 1, a1, B["h"] - d0, H + 1))
    if s == "S": cuts.append(box("tslot", a0, d0, z_in_top - 1, a1, d1, H + 1))
    if s == "W": cuts.append(box("tslot", d0, a0, z_in_top - 1, d1, a1, H + 1))
    if s == "E": cuts.append(box("tslot", B["w"] - d1, a0, z_in_top - 1, B["w"] - d0, a1, H + 1))
# engraved labels
td = P["text_depth"]
tx, ty = L.get("lid_text_pos", [30, 72])
cuts.append(text_mesh(L.get("lid_text", "SolarFleet"), tx, ty, H, L.get("lid_text_size", 9.0), 2 * td))
cuts.append(text_mesh(L.get("lid_subtext", ""), tx, ty - 9, H, 3.6, 2 * td))
for tf in L["top_features"]:
    if tf.get("label"):
        dx, dy = tf.get("label_d", [0, -6.5])
        cuts.append(text_mesh(tf["label"], tf["x"] + dx, tf["y"] + dy, H, 2.6, 2 * td))
for cn in L["edge_connectors"]:
    if not cn.get("label"):
        continue
    s = cn["side"]
    inset = 13.0 if cn.get("terminal") else 6.0
    if s == "N": cuts.append(text_mesh(cn["label"], cn["pos"], iy1 - inset, H, 2.6, 2 * td))
    if s == "S": cuts.append(text_mesh(cn["label"], cn["pos"], iy0 + inset, H, 2.6, 2 * td))
    if s == "W": cuts.append(text_mesh(cn["label"], ix0 + inset + 2, cn["pos"], H, 2.6, 2 * td))
    if s == "E": cuts.append(text_mesh(cn["label"], ix1 - inset - 2, cn["pos"], H, 2.6, 2 * td))
boolean(lid, cuts); remove(cuts)

# --------------------------------------------------------------------------- PCB preview
pcb_objs = []
if BOARD_GLB and os.path.exists(BOARD_GLB):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=BOARD_GLB)
    imported = [o for o in bpy.data.objects if o not in before]
    roots = [o for o in imported if o.parent is None]
    # KiCad exports in metres; detect and scale to mm, then move the board's
    # lower-left corner to (0, 0) and its underside onto the standoffs.
    dg = bpy.context.evaluated_depsgraph_get()
    def bounds(objs):
        lo, hi = Vector((1e9,) * 3), Vector((-1e9,) * 3)
        for o in objs:
            if o.type != 'MESH':
                continue
            for c in o.bound_box:
                w = o.matrix_world @ Vector(c)
                lo = Vector(map(min, lo, w)); hi = Vector(map(max, hi, w))
        return lo, hi
    lo, hi = bounds(imported)
    k = 1000.0 if (hi - lo).x < 2.0 else 1.0
    piv = bpy.data.objects.new("PCB_rev_A", None)
    C_PCB.objects.link(piv)
    for o in roots:
        o.parent = piv
    for o in imported:
        for c in list(o.users_collection):
            c.objects.unlink(o)
        C_PCB.objects.link(o)
    ox_, oy_ = L.get("glb_offset", [0, 0])
    piv.scale = (k, k, k)
    piv.location = (ox_, oy_, z_pcb_bot)
    bpy.context.view_layer.update()
    lo, hi = bounds(imported)
    print("BOARD_BOUNDS", [round(v, 2) for v in lo], [round(v, 2) for v in hi])
    pcb_objs = [o for o in imported if o.type == 'MESH']
else:
    pcb = rrect_prism("PCB", 0, 0, B["w"], B["h"], B.get("corner_r", 2), z_pcb_bot, z_pcb_top, C_PCB)
    hc = [cyl("h", hx, hy, z_pcb_bot - 1, z_pcb_top + 1, 3.2) for hx, hy in L["mount_holes"]]
    boolean(pcb, hc); remove(hc)
    pcb.data.materials.append(M_PCB); pcb_objs.append(pcb)

# plug-in OLED module (not in the KiCad model): 27 x 27 PCB with the glass on top
M_GLASS = mat("OLED_glass", (0.005, 0.005, 0.01, 1), 0.08)
for tf in L["top_features"]:
    if tf["type"] == "window":
        if tf.get("lid_mount"):
            mt = z_in_top - 0.3   # glass top just under the roof, PCB on the 1.8 mm bosses
            o = box("OLED_module_pcb", tf["x"] - 13.5, tf["y"] - 13.5, z_in_top - 3.4, tf["x"] + 13.5, tf["y"] + 13.5, z_in_top - 1.8, C_PCB)
            o.data.materials.append(M_BLUE)
            g = box("OLED_glass", tf["x"] - 13.0, tf["y"] - 8.0, z_in_top - 1.8, tf["x"] + 13.0, tf["y"] + 8.0, mt, C_PCB)
            g.data.materials.append(M_GLASS)
            pcb_objs += [o, g]
            continue
        mt = z_pcb_top + tf.get("module_top", 11.6)
        o = box("OLED_module_pcb", tf["x"] - 13.5, tf["y"] - 13.5 - 1.5, mt - 3.1, tf["x"] + 13.5, tf["y"] + 13.5 - 1.5, mt - 1.5, C_PCB)
        o.data.materials.append(M_BLUE)
        g = box("OLED_glass", tf["x"] - 13.0, tf["y"] - 9.0, mt - 1.5, tf["x"] + 13.0, tf["y"] + 8.5, mt, C_PCB)
        g.data.materials.append(M_GLASS)
        pcb_objs += [o, g]
# plug-in Ethernet and 4G boards in the side bay (generic outlines, for the preview only)
for m in L.get("bay_modules", []):
    sl = 1.0
    zb = P["floor"] + m.get("post_h", 4.0)
    o = box(m["name"] + "_pcb", m["x0"] + sl, m["y0"] + sl, zb, m["x1"] - sl, m["y1"] - sl, zb + 1.6, C_PCB)
    o.data.materials.append(M_BLUE); pcb_objs.append(o)
    if "rj45" in m:
        x0_, x1_, y0_, y1_ = m["rj45"]
        j = box(m["name"] + "_rj45", x0_, y0_, zb + 1.6, x1_ - 0.2, y1_, zb + 1.6 + m.get("comp_h", 14.0), C_PCB)
        j.data.materials.append(M_METAL); pcb_objs.append(j)
    else:
        c_ = box(m["name"] + "_modem", (m["x0"] + m["x1"]) / 2 - 12, (m["y0"] + m["y1"]) / 2 - 12, zb + 1.6, (m["x0"] + m["x1"]) / 2 + 12, (m["y0"] + m["y1"]) / 2 + 12, zb + 1.6 + m.get("comp_h", 6.0), C_PCB)
        c_.data.materials.append(M_METAL); pcb_objs.append(c_)

# --------------------------------------------------------------------------- interference check
def world_bvh(o, dg):
    from mathutils.bvhtree import BVHTree
    ev = o.evaluated_get(dg)
    me = ev.to_mesh()
    mw = o.matrix_world
    verts = [mw @ v.co for v in me.vertices]
    polys = [tuple(p.vertices) for p in me.polygons]
    ev.to_mesh_clear()
    return BVHTree.FromPolygons(verts, polys) if polys else None

def collisions(part, objs):
    dg = bpy.context.evaluated_depsgraph_get()
    bp = world_bvh(part, dg)
    hits = []
    for o in objs:
        bo = world_bvh(o, dg)
        if bo and bp.overlap(bo):
            # report the KiCad footprint (parent node name) rather than the sub-mesh
            n = o.parent.name if o.parent and o.parent.name != "PCB_rev_A" else o.name
            hits.append(n)
    return sorted(set(hits))

clash = {"Base": collisions(base, pcb_objs), "Lid": collisions(lid, pcb_objs)}
print("CLASH", json.dumps(clash))

bpy.data.collections.remove(C_CUT) if not C_CUT.objects else None

# --------------------------------------------------------------------------- export
os.makedirs(OUT, exist_ok=True)

def export_stl(ob, path):
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.wm.stl_export(filepath=path, export_selected_objects=True, global_scale=1.0, apply_modifiers=True)

# lid exported upside-down (flat roof on the print bed)
export_stl(base, os.path.join(OUT, "gateway_base.stl"))
lid_print = lid.copy(); lid_print.data = lid.data.copy(); C_PARTS.objects.link(lid_print)
lid_print.rotation_euler = (math.pi, 0, 0); lid_print.location = (0, 0, H + 0.6)
bake(lid_print)
export_stl(lid_print, os.path.join(OUT, "gateway_lid.stl"))
bpy.data.objects.remove(lid_print, do_unlink=True)

info = dict(outer_mm=[round(OW + 0, 2), round(OH, 2), round(H, 2)], split_z=round(z_split, 2),
            pcb_bottom_z=round(z_pcb_bot, 2), pcb_top_z=round(z_pcb_top, 2),
            screws="4 x M3 x 12 mm from below through base, PCB, into M3 heat-set inserts (4 mm OD) in the lid posts; nylon screw at the isolated corner",
            solver=SOLVER, base_tris=sum(len(p.vertices) - 2 for p in base.data.polygons),
            lid_tris=sum(len(p.vertices) - 2 for p in lid.data.polygons), surface_contacts=clash)
with open(os.path.join(OUT, "enclosure_info.json"), "w") as f:
    json.dump(info, f, indent=2)
print("ENCLOSURE", json.dumps(info))

# store for render script
scn["H"] = H; scn["z_split"] = z_split; scn["cx"] = cx; scn["cy"] = cy
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "solarfleet_gateway_enclosure.blend"))
