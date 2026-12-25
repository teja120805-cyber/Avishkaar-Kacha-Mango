import sys
_argv = sys.argv[:]
exec(open('/tmp/work/scripts/compose.py').read().split('XF = 8')[0])   # helpers + previous segments
sys.argv = _argv
OUT = sys.argv[1]
BLUE = (56, 189, 248)

def seg_title2(f, n):
    im = Image.new("RGB", (W, H), NAVY); a = fade(f, 0, n, 14)
    return overlay_text(im, [((W//2, 290), "SolarFleet", font("xb", 84), WHITE, a, "mm"),
                             ((W//2, 375), "Finding lost solar energy, string by string", font("m", 30), ORANGE, a, "mm"),
                             ((W//2, 435), "A simulation", font("r", 24), GREY, a, "mm")])

def seg_plant(f, n):
    im, pr = seq("plant")(f+1)
    im = badge(im, [SIM])
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
    callout(d, pr["BAD"], "One panel underperforming", fade(f, 80, 160), 70, -90, RED)
    callout(d, pr["STRING"], "String 2 · 12 panels in series · inverter GW50K-003", fade(f, 168, n+20), -60, -70, ORANGE)
    im = Image.alpha_composite(im.convert("RGBA"), lay).convert("RGB")
    im = caption(im, "A solar plant: 16 strings, 192 panels", fade(f, 6, 150), "Each string of 12 panels feeds one inverter input")
    im = caption(im, "In a series string, one weak panel drags down all 12", fade(f, 156, n+20), "The whole string loses output, not just the faulty panel")
    return im

# example loss model (shown on screen as assumptions)
KWP = 12*0.54; YIELD = 4.5; LOSS = 0.35; TARIFF = 7
DAILY = KWP*YIELD*LOSS
_plant_last = None
def seg_loss(f, n):
    global _plant_last
    if _plant_last is None:
        bg, _ = seq("plant")(288)
        bg = bg.filter(ImageFilter.GaussianBlur(6))
        _plant_last = Image.blend(bg, Image.new("RGB", (W, H), (8, 12, 20)), 0.72)
    im = _plant_last.copy(); d = ImageDraw.Draw(im, "RGBA")
    a = fade(f, 0, n+40, 12)
    d.text((80, 70), "If String 2 is left unfixed...", font=font("b", 40), fill=(*WHITE, int(255*a)))
    X0, Y0, X1, Y1 = 110, 170, 760, 560; DAYS = 180; YMAX = 2000
    def px(day, kwh): return (X0 + day/DAYS*(X1-X0), Y1 - kwh/YMAX*(Y1-Y0))
    for day in range(0, DAYS+1, 30):
        d.line((*px(day, 0), *px(day, YMAX)), fill=(255, 255, 255, int(25*a)))
        d.text((px(day, 0)[0], Y1+12), f"{day//30} mo", font=font("r", 16), fill=(*GREY, int(255*a)), anchor="mt")
    for k in range(0, YMAX+1, 500):
        d.line((*px(0, k), *px(DAYS, k)), fill=(255, 255, 255, int(25*a)))
        d.text((X0-12, px(0, k)[1]), f"{k:,}", font=font("r", 16), fill=(*GREY, int(255*a)), anchor="rm")
    d.text((X0, Y0-34), "Energy lost (kWh, cumulative)", font=font("sb", 17), fill=(*GREY, int(255*a)))
    t = ease((f-20)/150); day_now = DAYS*t
    if t > 0:
        pts = [px(dd, DAILY*dd) for dd in np.linspace(0, day_now, 60)]
        poly = pts + [px(day_now, 0), px(0, 0)]
        d.polygon(poly, fill=(*RED, 50)); d.line(pts, fill=(*RED, 255), width=4)
        x, y = pts[-1]; d.ellipse((x-7, y-7, x+7, y+7), fill=RED)
    for mo in (1, 3, 6):
        if day_now >= mo*30 - 0.5:
            x, y = px(mo*30, DAILY*mo*30); d.ellipse((x-5, y-5, x+5, y+5), fill=WHITE)
            d.text((x-10, y-14), f"{DAILY*mo*30:,.0f} kWh", font=font("sb", 16), fill=WHITE, anchor="rb")
    kwh = DAILY*day_now; rs = kwh*TARIFF
    cx = 830
    d.rounded_rectangle((cx, 170, cx+380, 470), 14, fill=(28, 34, 46, int(235*a)), outline=(*RED, int(160*a)), width=2)
    d.text((cx+24, 192), "LOST SO FAR", font=font("sb", 16), fill=(*GREY, int(255*a)))
    d.text((cx+24, 222), f"{kwh:,.0f} kWh", font=font("xb", 52), fill=(*RED, int(255*a)))
    d.text((cx+24, 300), f"₹{rs:,.0f}", font=font("xb", 52), fill=(*WHITE, int(255*a)))
    d.text((cx+24, 380), f"after {day_now/30:.1f} months", font=font("m", 20), fill=(*GREY, int(255*a)))
    d.text((cx+24, 412), f"≈ {DAILY*365:,.0f} kWh · ₹{DAILY*365*TARIFF:,.0f} a year", font=font("m", 18), fill=(*ORANGE, int(255*a)))
    d.text((80, 640), f"Example: one string of 12 × 540 W panels, {YIELD} kWh/kWp/day, running 35% below its peers, ₹{TARIFF}/kWh.",
           font=font("r", 16), fill=(*GREY, int(255*a)))
    d.text((80, 664), "Plant-level totals can hide one weak string. Across a fleet of plants, these losses add up.", font=font("r", 16), fill=(*GREY, int(255*a)))
    return im

def seg_tree(f, n):
    im = Image.new("RGB", (W, H), (15, 20, 30)); d = ImageDraw.Draw(im, "RGBA")
    d.text((W/2, 60), "Every inverter brand, one platform", font=font("b", 34), fill=WHITE, anchor="mm")
    def node(cx, cy, w, h, t, sub, col, a, big=False):
        if a <= 0: return
        d.rounded_rectangle((cx-w/2, cy-h/2, cx+w/2, cy+h/2), 12, fill=(28, 34, 46, int(255*a)), outline=(*col, int(255*a)), width=3)
        d.text((cx, cy-(10 if sub else 0)), t, font=font("b" if big else "sb", 26 if big else 20), fill=(*WHITE, int(255*a)), anchor="mm")
        if sub: d.text((cx, cy+16), sub, font=font("r", 14), fill=(*GREY, int(255*a)), anchor="mm")
    def edge(p0, p1, col, a, t):
        if a <= 0 or t <= 0: return
        (x0, y0), (x1, y1) = p0, p1; ym = (y0+y1)/2
        pts = [(x0, y0), (x0, ym), (x1, ym), (x1, y1)]
        # draw progressively along the elbow
        L = [abs(ym-y0), abs(x1-x0), abs(y1-ym)]; tot = sum(L); rem = tot*t
        for (a0, b0), l in zip(zip(pts, pts[1:]), L):
            if rem <= 0: break
            k = min(1, rem/l) if l else 1
            d.line((*a0, a0[0]+(b0[0]-a0[0])*k, a0[1]+(b0[1]-a0[1])*k), fill=(*col, int(255*a)), width=3); rem -= l
    GREEN = (34, 197, 94)
    root = (W/2, 150)
    node(*root, 260, 70, "SolarFleet", None, ORANGE, fade(f, 4, 10**6), True)
    mids = [((360, 300), "Cloud API connectors", "built · no extra hardware", GREEN, 20),
            ((920, 300), "Local Modbus RTU", "optional SolarFleet Gateway", BLUE, 34)]
    leaves = {0: ["SolarEdge", "Growatt", "Enphase"], 1: ["Any brand with a Modbus register map"]}
    for k, ((mx, my), t, sub, col, s0) in enumerate(mids):
        edge((root[0], root[1]+35), (mx, my-34), col, 1, ease((f-s0)/14))
        node(mx, my, 300, 68, t, sub, col, fade(f, s0+10, 10**6))
        L = leaves[k]; span = 150
        for j, name in enumerate(L):
            lx = mx + (j-(len(L)-1)/2)*span; ly = 470; s1 = s0 + 30 + j*8
            edge((mx, my+34), (lx, ly-28), col, 1, ease((f-s1)/12))
            node(lx, ly, max(136, d.textlength(name, font=font("sb", 20)) + 36), 56, name, None, col, fade(f, s1+8, 10**6))
    a = fade(f, 110, 10**6)
    d.text((360, 535), "Data pulled from each vendor's cloud", font=font("r", 16), fill=(*GREY, int(255*a)), anchor="mm")
    d.text((920, 535), "Read on site from the inverter's RS485 port", font=font("r", 16), fill=(*GREY, int(255*a)), anchor="mm")
    return caption(im, "Different brands, different portals: SolarFleet joins them", fade(f, 10, n+20), "One normalised view, whichever way the data comes in")

def seg_flowchart(f, n):
    im = Image.new("RGB", (W, H), (15, 20, 30)); d = ImageDraw.Draw(im, "RGBA")
    d.text((W/2, 60), "How SolarFleet works", font=font("b", 34), fill=WHITE, anchor="mm")
    steps = [("1  Collect", ["Inverter APIs", "or the gateway", "every 5-15 min"]),
             ("2  Normalise", ["One data model", "for every brand", "time-series store"]),
             ("3  Compare", ["String vs peers", "PR vs expected", "ML anomaly score"]),
             ("4  Alert", ["Which string", "how far below", "its peers"]),
             ("5  Fix & verify", ["Technician fixes", "output tracked", "alert resolved"])]
    bw, bh, gap = 200, 170, 44; x0 = (W - (5*bw + 4*gap))/2; y0 = 220
    active = int(min(max((f-20)/34, 0), 4.999)) if f >= 20 else -1
    for i, (t, lines) in enumerate(steps):
        a = fade(f, 6 + i*10, 10**6); x = x0 + i*(bw+gap)
        on = i <= active
        col = ORANGE if i == active else ((34, 197, 94) if on else (90, 100, 115))
        d.rounded_rectangle((x, y0, x+bw, y0+bh), 14, fill=(28, 34, 46, int(255*a)), outline=(*col, int(255*a)), width=3)
        d.text((x+18, y0+22), t, font=font("b", 21), fill=(*WHITE, int(255*a)))
        for j, ln in enumerate(lines):
            d.text((x+18, y0+66+j*28), ln, font=font("r", 17), fill=(*GREY, int(255*a)))
        if i < 4:
            ax = x+bw+6; ay = y0+bh/2
            d.line((ax, ay, ax+gap-14, ay), fill=(*GREY, int(255*a)), width=3)
            d.polygon([(ax+gap-12, ay), (ax+gap-24, ay-7), (ax+gap-24, ay+7)], fill=(*GREY, int(255*a)))
            if active >= i:
                tt = ((f*0.05) + i*0.3) % 1; cx = ax + (gap-24)*tt
                d.ellipse((cx-5, ay-5, cx+5, ay+5), fill=ORANGE)
    # loop-back arrow from 5 to 1
    a = fade(f, 175, 10**6)
    if a > 0:
        ly = y0+bh+60; xa = x0+bw/2; xb = x0+4*(bw+gap)+bw/2
        d.line((xb, y0+bh+6, xb, ly), fill=(*BLUE, int(255*a)), width=3)
        d.line((xb, ly, xa, ly), fill=(*BLUE, int(255*a)), width=3)
        d.line((xa, ly, xa, y0+bh+18), fill=(*BLUE, int(255*a)), width=3)
        d.polygon([(xa, y0+bh+8), (xa-8, y0+bh+22), (xa+8, y0+bh+22)], fill=(*BLUE, int(255*a)))
        d.text(((xa+xb)/2, ly+22), "keeps watching the string after the fix", font=font("m", 17), fill=(*BLUE, int(255*a)), anchor="mm")
    return caption(im, "From raw inverter data to a fixed string", fade(f, 10, n+20), "Collect · normalise · compare · alert · verify")

def seg_alert2(f, n):
    im, box = kenburns(ALERTS, f, n, (700, 520, 1500), (440, 470, 900))
    s = W/(box[2]-box[0])
    def m(x, y): return ((x-box[0])*s, (y-box[1])*s)
    a = fade(f, 30, n+20)
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
    if a > 0: d.rounded_rectangle((*m(146, 456), *m(676, 596)), 10, outline=(*RED, int(255*a)), width=4)
    im = Image.alpha_composite(im.convert("RGBA"), lay).convert("RGB")
    return caption(badge(im, [SF]), "In SolarFleet: the alert names the weak string", fade(f, 8, n+20), "String 2 on GW50K-003 is producing 35% less than the fleet average")

def seg_end2(f, n):
    im = Image.new("RGB", (W, H), NAVY); a = fade(f, 0, n+40, 14)
    return overlay_text(im, [((W//2, 270), "SolarFleet", font("xb", 72), WHITE, a, "mm"),
                             ((W//2, 350), "Every inverter. Every string. Losses found early.", font("sb", 34), ORANGE, a, "mm"),
                             ((W//2, 470), "Plant and gateway shown as 3D simulations. The gateway is an optional data logger: routed, not yet manufactured.", font("r", 17), GREY, a, "mm"),
                             ((W//2, 496), "Energy-loss figures are an illustrative example.", font("r", 17), GREY, a, "mm")])

SEGS = [(seg_title2, 72), (seg_plant, 288), (seg_loss, 240), (seg_tree, 216), (seg_flowchart, 240), (seg_alert2, 120),
        (seg_hero, 192), (seg_flow, 264), (seg_end2, 100)]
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
