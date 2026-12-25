import json, math, os, subprocess, sys
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter
W, H, FPS = 1280, 720, 24
OUT = sys.argv[1]
ONLY = [int(x) for x in sys.argv[2].split(",")] if len(sys.argv) > 2 else None  # frame numbers to dump as stills
F = "/usr/share/fonts/opentype/inter/"
def font(w, s): return ImageFont.truetype(F + {"r": "Inter-Regular.otf", "m": "Inter-Medium.otf", "sb": "Inter-SemiBold.otf", "b": "Inter-Bold.otf", "xb": "Inter-ExtraBold.otf"}[w], s)
NAVY = (11, 17, 28); ORANGE = (245, 158, 11); WHITE = (240, 244, 248); GREY = (148, 163, 184); RED = (239, 68, 68); GREEN = (34, 197, 94)
P = "/mnt/project-files/avishkaar/"

def ease(t): t = min(max(t, 0), 1); return t*t*(3-2*t)
def fade(f, a, b, d=10):  # alpha for an element visible from a to b
    return min(ease((f-a)/d), ease((b-f)/d))

def load(p, size=None):
    im = Image.open(p).convert("RGB")
    return im.resize(size, Image.LANCZOS) if size else im

def overlay_text(base, items):
    """items: list of (xy, text, font, color(rgb), alpha, anchor)"""
    lay = Image.new("RGBA", base.size, (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
    for xy, t, fn, col, a, anc in items:
        if a <= 0: continue
        d.text(xy, t, font=fn, fill=(*col, int(255*a)), anchor=anc)
    return Image.alpha_composite(base.convert("RGBA"), lay).convert("RGB")

def caption(im, text, a, sub=None):
    if a <= 0: return im
    lay = Image.new("RGBA", im.size, (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
    fn = font("sb", 30); fs = font("r", 21)
    tw = d.textlength(text, font=fn); sw = d.textlength(sub, font=fs) if sub else 0
    bw = max(tw, sw) + 56; bh = 64 + (32 if sub else 0)
    x0, y0 = 60, H - 60 - bh + int(12*(1-a))
    d.rounded_rectangle((x0, y0, x0+bw, y0+bh), 10, fill=(8, 12, 20, int(205*a)))
    d.rectangle((x0, y0+10, x0+6, y0+bh-10), fill=(*ORANGE, int(255*a)))
    d.text((x0+28, y0+16), text, font=fn, fill=(*WHITE, int(255*a)))
    if sub: d.text((x0+28, y0+58), sub, font=fs, fill=(*GREY, int(255*a)))
    return Image.alpha_composite(im.convert("RGBA"), lay).convert("RGB")

def badge(im, texts, a=1.0):
    lay = Image.new("RGBA", im.size, (0, 0, 0, 0)); d = ImageDraw.Draw(lay); fn = font("sb", 16)
    x = 40
    for t, col in texts:
        w = d.textlength(t, font=fn) + 28
        d.rounded_rectangle((x, 32, x+w, 62), 15, fill=(8, 12, 20, int(190*a)), outline=(*col, int(255*a)), width=2)
        d.text((x+14, 47), t, font=fn, fill=(*col, int(255*a)), anchor="lm"); x += w + 10
    return Image.alpha_composite(im.convert("RGBA"), lay).convert("RGB")

SIM = ("3D SIMULATION", ORANGE)
DESIGN = ("Design render: board not yet manufactured", GREY)

def callout(d, p, text, a, dx=60, dy=-70, col=ORANGE):
    if a <= 0 or p is None: return
    x, y = p; ex, ey = x+dx, y+dy; fn = font("sb", 20)
    d.ellipse((x-6, y-6, x+6, y+6), outline=(*col, int(255*a)), width=3)
    d.line((x, y, ex, ey), fill=(*col, int(255*a)), width=2)
    tw = d.textlength(text, font=fn)
    bx0 = ex if dx >= 0 else ex - tw - 24
    d.rounded_rectangle((bx0, ey-18, bx0+tw+24, ey+18), 8, fill=(8, 12, 20, int(215*a)), outline=(*col, int(200*a)), width=1)
    d.text((bx0+12, ey), text, font=fn, fill=(*WHITE, int(255*a)), anchor="lm")

# ---------------------------------------------------------------- segments
OPT = ("Optional data logger", (56, 189, 248))
def seg_title(f, n):
    im = Image.new("RGB", (W, H), NAVY)
    a = fade(f, 0, n, 14)
    return overlay_text(im, [((W//2, 290), "SolarFleet", font("xb", 84), WHITE, a, "mm"),
                             ((W//2, 375), "One dashboard for every solar inverter, any brand", font("m", 30), ORANGE, a, "mm"),
                             ((W//2, 435), "How the data flows: a simulation", font("r", 24), GREY, a, "mm")])

def seq(name):
    d = f"/tmp/work/r_{name}"; pj = json.load(open(f"{d}/proj.json"))
    def get(f):
        im = load(f"{d}/{f:04d}.jpg", (W, H)); pr = {k: (v[0]*W, (1-v[1])*H) for k, v in pj[str(f)].items()}
        return im, pr
    return get

def seg_roof(f, n):
    im, pr = seq("roof")(f+1)
    im = badge(im, [SIM])
    im = caption(im, "Rooftop and plant inverters from many brands", fade(f, 6, 80), "Each brand keeps its data in its own portal")
    im = caption(im, "SolarFleet brings them all into one place", fade(f, 86, n+20), "Through inverter APIs first, a local data logger only where needed")
    return im

def seg_paths(f, n):
    im = Image.new("RGB", (W, H), (15, 20, 30)); d = ImageDraw.Draw(im, "RGBA")
    def box(x, y, w, h, t, sub, col, a, dashed=False):
        if a <= 0: return
        d.rounded_rectangle((x, y, x+w, y+h), 14, fill=(28, 34, 46, int(255*a)), outline=(*col, int(255*a)), width=3)
        d.text((x+w/2, y+h/2-(12 if sub else 0)), t, font=font("sb", 24), fill=(*WHITE, int(255*a)), anchor="mm")
        if sub: d.text((x+w/2, y+h/2+18), sub, font=font("r", 16), fill=(*GREY, int(255*a)), anchor="mm")
    def arrow(p0, p1, col, a, t, dashed=False):
        if a <= 0: return
        x0, y0 = p0; x1, y1 = p1; L = math.hypot(x1-x0, y1-y0); ux, uy = (x1-x0)/L, (y1-y0)/L
        step = 14 if dashed else L
        s0 = 0
        while s0 < L - 12:
            s1 = min(s0 + (8 if dashed else L-12), L-12)
            d.line((x0+ux*s0, y0+uy*s0, x0+ux*s1, y0+uy*s1), fill=(*col, int(255*a)), width=4); s0 += step
        d.polygon([(x1, y1), (x1-ux*16-uy*9, y1-uy*16+ux*9), (x1-ux*16+uy*9, y1-uy*16-ux*9)], fill=(*col, int(255*a)))
        for k in range(3):  # moving data dots
            tt = ((f*0.02) + k/3) % 1
            cx, cy = x0+ux*L*tt, y0+uy*L*tt; d.ellipse((cx-6, cy-6, cx+6, cy+6), fill=(*col, int(255*a)))
    BLUE = (56, 189, 248)
    a1 = fade(f, 4, n+40); a2 = fade(f, 14, n+40); a3 = fade(f, 40, n+40)
    d.text((W/2, 70), "Two ways the data gets into SolarFleet", font=font("b", 34), fill=(*WHITE, int(255*a1)), anchor="mm")
    box(70, 300, 230, 110, "Inverter", "any brand", GREY, a1)
    box(980, 280, 240, 150, "SolarFleet", "normalise · analyse · alert", ORANGE, a1)
    box(470, 150, 300, 100, "Vendor cloud API", "Growatt · SolarEdge · Enphase", (34, 197, 94), a2)
    arrow((300, 330), (470, 210), (34, 197, 94), a2, f); arrow((770, 200), (980, 320), (34, 197, 94), a2, f)
    d.text((620, 128), "MAIN PATH · no extra hardware", font=font("sb", 15), fill=(34, 197, 94, int(255*a2)), anchor="mm")
    box(470, 460, 300, 100, "SolarFleet Gateway", "RS485 Modbus · Wi-Fi / 4G", BLUE, a3)
    arrow((300, 385), (470, 505), BLUE, a3, f, True); arrow((770, 505), (980, 395), BLUE, a3, f, True)
    d.text((620, 585), "OPTIONAL · for inverters with no cloud API or no internet", font=font("sb", 15), fill=(*BLUE, int(255*a3)), anchor="mm")
    return im

def seg_hero(f, n):
    im, pr = seq("hero")(f+1)
    im = badge(im, [OPT, DESIGN])
    im = caption(im, "Optional: the SolarFleet Gateway data logger", fade(f, 6, 95), "For sites where the inverter has no cloud API or no internet")
    im = caption(im, "Inside: our routed KiCad board", fade(f, 100, n+20), "ESP32-S3 · isolated RS485 · Wi-Fi, Ethernet or 4G · microSD buffer")
    return im

REGS = [("status", "1  normal"), ("pv_power_w", "2,184 W"), ("pv1_v", "412.6 V"), ("pv2_a", "3.1 A  (low)"), ("ac_power_w", "2,071 W"), ("e_today_kwh", "9.6 kWh"), ("inv_temp_c", "48.5 °C")]
def seg_flow(f, n):
    im, pr = seq("flow")(f+1)
    im = badge(im, [OPT, DESIGN])
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
    callout(d, pr["J3"], "RS485 from the inverter", fade(f, 25, 120), -60, -40)
    callout(d, pr["OPTO"], "Isolation barrier (1.5 kV class)", fade(f, 60, 145), -80, -60)
    callout(d, pr["ESP32"], "ESP32-S3 reads the registers", fade(f, 150, n+20), -230, 50)
    callout(d, pr["ANT"], "JSON over HTTPS to SolarFleet", fade(f, 170, n+20), -90, -80, (56, 189, 248))
    a = fade(f, 50, n+20)
    if a > 0:
        x0, y0 = W - 360, 90; fn = font("m", 17); fh = font("sb", 15)
        d.rounded_rectangle((x0, y0, x0+330, y0+44+len(REGS)*26), 10, fill=(8, 12, 20, int(215*a)), outline=(*ORANGE, int(160*a)))
        d.text((x0+16, y0+14), "MODBUS POLL · inverter 1 · every 30 s", font=fh, fill=(*ORANGE, int(255*a)))
        k = int((f-50)/6)
        for i, (r, v) in enumerate(REGS):
            if i > k: break
            col = RED if "low" in v else WHITE
            d.text((x0+16, y0+40+i*26), r, font=fn, fill=(*GREY, int(255*a)))
            d.text((x0+314, y0+40+i*26), v, font=fn, fill=(*col, int(255*a)), anchor="ra")
    im = Image.alpha_composite(im.convert("RGBA"), lay).convert("RGB")
    im = caption(im, "Registers in, JSON out, straight to SolarFleet", fade(f, 4, n+20), "Isolated RS485 in, parsed by the ESP32-S3, buffered to microSD when offline")
    return im

def kenburns(img, f, n, r0, r1):
    t = ease(f/n)
    cx, cy, cw = [a + (b-a)*t for a, b in zip(r0, r1)]
    cw = min(cw, img.width, img.height*16/9); ch = cw*9/16
    cx = min(max(cx, cw/2), img.width-cw/2); cy = min(max(cy, ch/2), img.height-ch/2)
    box = (cx-cw/2, cy-ch/2, cx+cw/2, cy+ch/2)
    return img.resize((W, H), Image.BICUBIC, box=box), box

SF = ("SolarFleet dashboard", (56, 189, 248))
MAP = load(P + "solarfleet-screens/shot-02b-dashboard-map.png")
SITE = load(P + "solarfleet-screens/shot-04-site-detail.png")
ML = load(P + "solarfleet-screens/shot-06-ml-insights.png")
ALERTS = load(P + "solarfleet-screens/shot-05-alerts.png")
def seg_map(f, n):
    im, _ = kenburns(MAP, f, n, (949, 500, 1898), (900, 700, 1400))
    return caption(badge(im, [SF]), "Every site and every brand in one view", fade(f, 6, n+20), "Normalised data from all inverters, with a fleet energy forecast")
def seg_site(f, n):
    im, _ = kenburns(SITE, f, n, (949, 420, 1800), (949, 520, 1500))
    return caption(badge(im, [SF]), "Per-site power, energy and performance ratio", fade(f, 6, n+20), "Daily roll-ups and exports for owners and O&M teams")
def seg_alert(f, n):
    im, box = kenburns(ALERTS, f, n, (949, 600, 1898), (480, 470, 1000))
    s = W/(box[2]-box[0])
    def m(x, y): return ((x-box[0])*s, (y-box[1])*s)
    a = fade(f, 50, n+20)
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
    if a > 0:
        p0, p1 = m(146, 456), m(676, 596)
        d.rounded_rectangle((*p0, *p1), 10, outline=(*RED, int(255*a)), width=4)
    im = Image.alpha_composite(im.convert("RGBA"), lay).convert("RGB")
    return caption(badge(im, [SF]), "Rule and ML alerts catch the loss early", fade(f, 10, n+20), "String 2 on GW50K-003 is producing 35% less than the fleet average")
def seg_ml(f, n):
    im, _ = kenburns(ML, f, n, (949, 600, 1898), (949, 820, 1600))
    return caption(badge(im, [SF]), "Forecasts and anomaly scores for every inverter", fade(f, 6, n+20), "Physics baseline + LightGBM forecast · IsolationForest anomalies")

def iv():
    I = np.linspace(0, 1.2, 400); a = 1.15; Voc = 21.5
    Vh = np.maximum(Voc + a*np.log(np.maximum(1 - I/1.2, 1e-9)), 0)
    Vm = np.where(I <= 0.45, Vh - 0.15, np.maximum(Vh*0.42 - 0.3, 0))
    o = np.argsort(Vh); o2 = np.argsort(Vm)
    return (Vh[o], I[o]), (Vm[o2], I[o2])
HEAL, MEAS = iv()
def seg_iv(f, n):
    im = Image.new("RGB", (W, H), (15, 20, 30)); d = ImageDraw.Draw(im, "RGBA")
    X0, Y0, X1, Y1 = 110, 120, 760, 495
    def px(v, i): return (X0 + v/24*(X1-X0), Y1 - i/1.4*(Y1-Y0))
    for v in range(0, 25, 4):
        d.line((*px(v, 0), *px(v, 1.4)), fill=(255, 255, 255, 22)); d.text((px(v, 0)[0], Y1+12), str(v), font=font("r", 16), fill=GREY, anchor="mt")
    for i in np.arange(0, 1.41, 0.2):
        d.line((*px(0, i), *px(24, i)), fill=(255, 255, 255, 22)); d.text((X0-12, px(0, i)[1]), f"{i:.1f}", font=font("r", 16), fill=GREY, anchor="rm")
    d.text(((X0+X1)/2, Y1+40), "Voltage (V)", font=font("m", 17), fill=GREY, anchor="mt")
    d.text((X0, 78), "I-V CURVE · String 2, module 7", font=font("sb", 18), fill=GREY)
    d.line([px(v, i) for v, i in zip(*HEAL)], fill=(160, 170, 185, 255), width=3)
    t = ease((f-8)/40)
    if t > 0:
        vmax = t*21.5; pts = [px(v, i) for v, i in zip(*MEAS) if v <= vmax]
        if len(pts) > 1: d.line(pts, fill=(*ORANGE, 255), width=4)
    d.line((X1-300, 90, X1-275, 90), fill=(160, 170, 185), width=3); d.text((X1-268, 90), "Healthy reference", font=font("r", 15), fill=GREY, anchor="lm")
    d.line((X1-120, 90, X1-95, 90), fill=ORANGE, width=4); d.text((X1-88, 90), "Measured", font=font("r", 15), fill=GREY, anchor="lm")
    ac = fade(f, 50, 10**6)
    if ac > 0:
        x0 = 810 + int(30*(1-ac)); y0 = 160
        d.rounded_rectangle((x0, y0, x0+420, y0+250), 14, fill=(28, 34, 46, int(255*ac)), outline=(255, 255, 255, int(30*ac)))
        d.text((x0+24, y0+22), "PV DOCTOR · DIAGNOSIS", font=font("sb", 15), fill=(*GREY, int(255*ac)))
        d.text((x0+24, y0+50), "Partial shading", font=font("b", 38), fill=(*RED, int(255*ac)))
        for j, (k, v) in enumerate([("Power lost", "52 %"), ("Loss on a 3 kW roof", "₹15,900 / yr")]):
            yy = y0+112+j*40; d.text((x0+24, yy), k, font=font("r", 18), fill=(*GREY, int(255*ac))); d.text((x0+396, yy), v, font=font("sb", 18), fill=(*WHITE, int(255*ac)), anchor="ra")
        d.rounded_rectangle((x0+20, y0+192, x0+400, y0+232), 8, fill=(16, 80, 60, int(255*ac)))
        d.text((x0+210, y0+212), "Cause sent back to the SolarFleet alert", font=font("sb", 16), fill=(*WHITE, int(255*ac)), anchor="mm")
    im = badge(im, [("Optional add-on", ORANGE), ("Simulated curve", GREY)])
    return caption(im, "Add-on: PV Doctor confirms the cause on site", fade(f, 6, n+20), "Traces the panel's I-V curve and closes the alert with the real cause")

def seg_end(f, n):
    im = Image.new("RGB", (W, H), NAVY); a = fade(f, 0, n+40, 14)
    return overlay_text(im, [((W//2, 270), "SolarFleet", font("xb", 72), WHITE, a, "mm"),
                             ((W//2, 350), "Every inverter. One view. Losses found early.", font("sb", 36), ORANGE, a, "mm"),
                             ((W//2, 480), "The gateway is an optional data logger, shown as a design render: routed, not yet manufactured.", font("r", 18), GREY, a, "mm")])

SEGS = [(seg_title, 72), (seg_roof, 168), (seg_paths, 144), (seg_hero, 192), (seg_flow, 264), (seg_map, 120), (seg_site, 96), (seg_alert, 170), (seg_ml, 120), (seg_end, 110)]
XF = 8
def frames():
    prev_tail = []
    for k, (fn, n) in enumerate(SEGS):
        for f in range(n):
            im = fn(f, n)
            if k > 0 and f < XF and prev_tail:
                im = Image.blend(prev_tail[f], im, (f+1)/(XF+1))
            if k < len(SEGS)-1 and f >= n-XF:
                if f == n-XF: prev_tail = []
                prev_tail.append(im); continue
            yield im
total = sum(n for _, n in SEGS) - XF*(len(SEGS)-1)
if ONLY:
    for i, im in enumerate(frames()):
        if i in ONLY: im.save(f"{OUT}_{i:04d}.jpg", quality=88)
        if i > max(ONLY): break
else:
    p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                          "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", OUT], stdin=subprocess.PIPE)
    for im in frames(): p.stdin.write(im.tobytes())
    p.stdin.close(); p.wait(); print("frames", total, "seconds", total/FPS)
