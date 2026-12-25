"""
PV Doctor - Raspberry Pi (or laptop) server.

  python3 server.py                     # simulation only, no ESP needed
  python3 server.py --serial auto       # also talk to the ESP over USB
  python3 server.py --serial /dev/ttyUSB0 --port 8000

Open http://<pi-ip>:8000 on a laptop/phone on the same Wi-Fi.

Input sources (switch in the web page):
  sim     : physics simulator. Fault picked with buttons, or driven live by the
            ESP sensors (hand over the ultrasonic sensor = shade, light sensor = sun).
  manual  : real panel + hand-switched load resistors. ESP reads the panel voltage,
            you type the load resistance, current = V / R. Several points make the curve.
  esp     : the ESP sends a whole curve itself ({"type":"curve","v":[..],"i":[..]}).
"""
import argparse
import glob
import json
import os
import threading
import time
import urllib.request

import numpy as np
from flask import Flask, jsonify, request, send_from_directory

import diagnose as dx
from pvsim import simulate, FAULTS, DEFAULT_PANEL

HERE = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__, static_folder=os.path.join(HERE, "static"))
lock = threading.Lock()

S = dict(
    source="sim",
    baseline=None,          # healthy reference curve
    curve=None,             # latest curve
    result=None,            # latest diagnosis
    history=[],             # last diagnoses
    sensors={},             # latest ESP sensor packet
    esp_connected=False,
    esp_log=[],
    manual_points=[],       # [(v, i)]
    sim=dict(fault="healthy", severity=0.6, live=False),
    phone=os.environ.get("PVD_PHONE", ""),
    solarfleet_url=os.environ.get("SOLARFLEET_URL", ""),
    alert_id=os.environ.get("SOLARFLEET_ALERT", "SF-ALERT-0042"),
    site=os.environ.get("PVD_SITE", "Demo rooftop, String 2"),
    sms_auto=False,
    last_sms_fault=None,
    pending_clean=None,     # diagnosis before the wiper ran
    oled=True,              # push each verdict to the ESP's OLED
    truth=None,             # emulator fault log (scoring only)
    tester={},
    trial=dict(on=False, rows=[]),
    emu_connected=False,
)
cam = dict(cap=None, lock=threading.Lock(), last=None, at=0)
rng = np.random.default_rng()


def log(msg):
    S["esp_log"] = (S["esp_log"] + [time.strftime("%H:%M:%S ") + msg])[-30:]
    print(msg, flush=True)


# ------------------------------------------------------------------ serial
ports = {}          # serial port name -> open pyserial object
INGEST_URL = os.environ.get("SOLARFLEET_INGEST_URL", "")
_last_ingest = [0.0]


def esp_send(line):
    """Send a command to the tester (or the model-panel ESP): the port that sends curves/sensors."""
    name = S.get("cmd_port")
    sp = ports.get(name) if name else None
    if sp is None:
        cand = [v for k, v in ports.items() if k != S.get("emu_port")]
        sp = cand[0] if len(cand) == 1 else None
    if sp is None:
        log("tester not connected; would send: " + line[:60])
        return False
    try:
        sp.write((line.strip() + "\n").encode())
        return True
    except Exception as e:
        log(f"serial write failed: {e}")
        return False


def port_reader(name, baud):
    import serial  # pyserial
    try:
        sp = serial.Serial(name, baud, timeout=1)
    except Exception as e:
        log(f"can't open {name}: {e}")
        return
    ports[name] = sp
    log(f"serial port open: {name}")
    try:
        while True:
            raw = sp.readline()
            if not raw:
                continue
            line = raw.decode(errors="ignore").strip()
            if not line.startswith("{"):
                if line:
                    log(f"{name}: {line[:100]}")
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get("type") == "truth":
                S["emu_port"] = name
            else:
                S["cmd_port"] = name
            on_esp_message(msg)
    except Exception as e:
        log(f"{name} closed: {e}")
    finally:
        ports.pop(name, None)
        try:
            sp.close()
        except Exception:
            pass


def serial_thread(spec, baud):
    """spec = 'auto' (every USB serial port, rescanned) or a comma list of ports."""
    from serial.tools import list_ports
    started = {}
    while True:
        if spec == "auto":
            names = [p.device for p in list_ports.comports()
                     if p.vid is not None or "USB" in p.device or "ACM" in p.device]
        else:
            names = [n.strip() for n in spec.split(",") if n.strip()]
        for n in names:
            t = started.get(n)
            if t is None or not t.is_alive():
                started[n] = threading.Thread(target=port_reader, args=(n, baud), daemon=True)
                started[n].start()
        S["esp_connected"] = S.get("cmd_port") in ports
        S["emu_connected"] = S.get("emu_port") in ports
        time.sleep(3)


def forward_ingest(truth):
    """Send string power to SolarFleet every 5 s, like an inverter's MPPT reading."""
    if not INGEST_URL or time.time() - _last_ingest[0] < 5:
        return
    _last_ingest[0] = time.time()
    payload = dict(site=S["site"], string="String 2", power_w=truth.get("pmp_w"), voc=truth.get("voc"),
                   isc=truth.get("isc"), source="string-emulator", at=time.time())
    def go():
        try:
            req = urllib.request.Request(INGEST_URL, data=json.dumps(payload).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
            urllib.request.urlopen(req, timeout=4).read()
        except Exception as e:
            log(f"SolarFleet ingest failed: {e}")
    threading.Thread(target=go, daemon=True).start()


def on_esp_message(msg):
    t = msg.get("type")
    if t == "truth":
        # Emulator's record of what the judge did. Used ONLY for scoring after a verdict and for
        # SolarFleet telemetry; the diagnosis never reads it.
        with lock:
            S["truth"] = dict(msg, at=time.time())
        forward_ingest(msg)
        return
    if t == "tester":
        with lock:
            S["tester"] = dict(msg, at=time.time())
        return
    if t == "sensors":
        with lock:
            S["sensors"] = dict(msg, at=time.time())
    elif t == "curve":
        with lock:
            run_diagnosis(dict(v=msg["v"], i=msg["i"], G=msg.get("g"), temp=msg.get("temp")), "esp")
    elif t == "cleaned":
        log("ESP: wiper finished, re-testing")
        with lock:
            S["sensors"]["dust"] = 0          # the ESP clears dust after wiping; don't wait for the next packet
            if S["source"] == "esp":
                esp_send("SWEEP")
            else:
                S["sim"]["fault"] = "healthy"
                run_diagnosis(make_sim_curve(), "sim")
    elif t in ("sms", "hello", "gsm"):
        log("ESP " + json.dumps(msg)[:160])


# ------------------------------------------------------------------ core
OPT_TILT = float(os.environ.get("PVD_OPT_TILT", 18))   # best tilt at Tekkali (~18.6 deg N latitude)


def sensors_to_sim():
    """Map the model panel's real sensors onto the simulator.
    Returns (fault, severity, G_panel, G_reference, temp_c, tilt_dev_deg)."""
    s = S["sensors"]
    fault, sev = S["sim"]["fault"], S["sim"]["severity"]
    G, Gref, temp, tdev = 1.0, 1.0, 32.0, 0.0
    if S["sim"]["live"] and s and time.time() - s.get("at", 0) < 5:
        d = s.get("dist_cm")
        live = None
        # one fault at a time, most serious first
        if s.get("bypass"):
            live = ("bypass_diode_short", 1.0)
        elif d is not None and 0 < d < 30:
            live = ("partial_shading", float(np.clip((30 - d) / 25, 0.15, 1.0)))
        elif s.get("conn"):
            live = ("series_resistance", 0.6)
        elif s.get("dust"):
            live = ("soiling", 0.55)
        fault, sev = live if live else ("healthy", 0.0)
        if s.get("light") is not None and s.get("light_max"):
            G = Gref = float(np.clip(s["light"] / s["light_max"], 0.45, 1.0))
        if s.get("temp_c") is not None:
            temp = float(s["temp_c"]) + 15     # panel runs ~15 C above air in sun
        if s.get("tilt_deg") is not None:
            tdev = abs(float(s["tilt_deg"]) - OPT_TILT)
            # simplified: sun along the best-tilt normal, panel loses cos(angle error)
            G = G * max(np.cos(np.radians(min(tdev, 80))), 0.2)
    return fault, sev, G, Gref, temp, tdev


def make_sim_curve(fault=None, sev=None):
    f, s, G, Gref, temp, tdev = sensors_to_sim()
    fault = fault or f
    sev = s if sev is None else sev
    c = simulate(fault, sev, G=G, temp_c=temp, rng=rng,
                 shaded_cells=2 if fault == "partial_shading" else None)
    c["G"] = Gref          # the irradiance reference sits flat/at the right angle, not on the panel
    c["sim_truth"] = fault
    c["tilt_dev"] = tdev
    return c


TILT_FIX = "Re-angle the panel: about {opt:.0f} deg tilt facing south. It is {dev:.0f} deg off."


def fuse_tilt(r, curve):
    """Sensor fusion: a uniform current loss looks like dust on the curve alone.
    If the MPU6050 says the panel is badly tilted and the loss matches cos(angle), call it tilt."""
    tdev = curve.get("tilt_dev")
    if tdev is None:
        s = S["sensors"]
        if s.get("tilt_deg") is not None:
            tdev = abs(float(s["tilt_deg"]) - OPT_TILT)
    if tdev is None or tdev < 20 or r["fault"] not in ("soiling", "healthy"):
        return r
    expected = 100 * (1 - np.cos(np.radians(min(tdev, 80))))
    if r["fault"] == "soiling" and r["power_loss_pct"] > expected + 12:
        r["why"] += f" Panel is also tilted {tdev:.0f} deg off, which explains only ~{expected:.0f}% of it."
        return r
    r.update(fault="wrong_tilt", label="Wrong tilt angle",
             why=f"Current is down evenly (looks like dust on the curve alone), but the tilt sensor shows the panel "
                 f"{tdev:.0f} deg away from the best angle, which explains a ~{expected:.0f}% loss.",
             fix=TILT_FIX.format(opt=OPT_TILT, dev=tdev),
             method=r.get("method", "") + " + MPU6050 tilt fusion")
    return r


def run_diagnosis(curve, source):
    if S["baseline"] is None:
        S["baseline"] = curve
        S["curve"] = curve
        S["result"] = dict(fault="baseline", label="Healthy reference saved",
                           why="First curve stored as the healthy reference. Now create a fault and sweep again.",
                           fix="", confidence=1.0, power_loss_pct=0, rupees_per_year=0,
                           stats={}, method="")
        return S["result"]
    r = dx.diagnose(curve, S["baseline"])      # curve + healthy reference only
    r = fuse_tilt(r, curve)
    r["source"] = source
    score_trial(r, source)                      # the verdict is final before the truth is looked at
    r["time"] = time.strftime("%H:%M:%S")
    if "sim_truth" in curve:
        r["sim_truth"] = curve["sim_truth"]
    pc = S["pending_clean"]
    if pc:
        S["pending_clean"] = None
        before = pc["stats"]["pmax"]
        after = r["stats"]["pmax"]
        gain = 100 * (after - before) / max(before, 1e-9)
        ac = dict(before_label=pc["label"], before_pmax=before, after_pmax=after, gain_pct=round(gain, 1),
                  text=f"After cleaning: {pc['label']} -> {r['label']}, power {before:.2f} -> {after:.2f} W ({gain:+.0f}%). ")
        S["clean_banner"] = dict(ac, until=time.time() + 12)
        if r["fault"] == "healthy":
            threading.Thread(target=report_solarfleet, args=(r, "resolved"), daemon=True).start()
    cb = S.get("clean_banner")
    if cb and time.time() < cb["until"]:
        r["after_clean"] = {k: v for k, v in cb.items() if k != "until"}
        r["why"] = cb["text"] + r["why"]
    S["curve"], S["result"] = curve, r
    if S["oled"] and S.get("cmd_port") in ports:
        esp_send(f"SHOW|{r['label'][:21]}|{r['confidence']*100:.0f}% sure, -{r['power_loss_pct']:.0f}% power"
                 f"|Pmax {r['stats']['pmax']:.2f} W|{short_fix(r['fault'])}")
    if not S["history"] or S["history"][0]["label"] != r["label"] or source != "sim":
        S["history"] = ([dict(time=r["time"], label=r["label"], conf=r["confidence"],
                              loss=r["power_loss_pct"], source=source)] + S["history"])[:12]
    if S["sms_auto"] and r["fault"] != "healthy" and r["confidence"] >= 0.7 \
            and S["last_sms_fault"] != r["fault"]:
        send_sms(r)
    return r


def short_fix(fault):
    return dict(healthy="No action needed", soiling="Clean the panel", partial_shading="Remove the shade",
                series_resistance="Check connectors", bypass_diode_short="Replace bypass diode",
                wrong_tilt=f"Tilt to ~{OPT_TILT:.0f} deg").get(fault, "")


def score_trial(r, source):
    tr = S["trial"]
    if not tr["on"] or source != "esp":
        return
    t = S.get("truth")
    if not t or time.time() - t.get("at", 0) > 3:
        r["reveal"] = dict(truth=None, correct=None, note="no emulator log")
        return
    faults = list(t.get("faults") or [])
    correct = (r["fault"] in faults) or (r["fault"] == "healthy" and not faults)
    names = [dx.LABELS.get(f, f) for f in (faults or ["healthy"])]
    r["reveal"] = dict(truth=names, correct=correct)
    tr["rows"].insert(0, dict(time=time.strftime("%H:%M:%S"), said=r["label"], did=" + ".join(names),
                              correct=correct, conf=r["confidence"]))


def sms_text(r):
    return (f"PV Doctor {S['site']}: {r['label']} ({r['confidence']*100:.0f}%). "
            f"Loss {r['power_loss_pct']:.0f}% ~Rs{r['rupees_per_year']}/yr. Fix: {r['fix']}")[:158]


def send_sms(r):
    if not S["phone"]:
        log("no phone number set for SMS")
        return False
    S["last_sms_fault"] = r["fault"]
    txt = sms_text(r).replace("|", "/")
    return esp_send(f"SMS|{S['phone']}|{txt}")


# ------------------------------------------------------------------ routes
@app.route("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.route("/api/state")
def state():
    with lock:
        def pack(c):
            return None if c is None else dict(v=list(map(float, c["v"])), i=list(map(float, c["i"])))
        return jsonify(source=S["source"], baseline=pack(S["baseline"]), curve=pack(S["curve"]),
                       result=S["result"], history=S["history"], sensors=S["sensors"],
                       esp_connected=S.get("cmd_port") in ports, esp_log=S["esp_log"][-8:],
                       manual_points=S["manual_points"], sim=S["sim"], phone=S["phone"],
                       site=S["site"], alert_id=S["alert_id"], sms_auto=S["sms_auto"],
                       solarfleet=bool(S["solarfleet_url"]),
                       model=bool(dx.load_model()), live_fault=sensors_to_sim()[0],
                       opt_tilt=OPT_TILT, has_cam=cam["last"] is not None,
                       emu_connected=S.get("emu_port") in ports, trial=S["trial"],
                       tester=S["tester"])


@app.post("/api/trial")
def trial():
    d = request.get_json(force=True)
    with lock:
        if "on" in d:
            S["trial"]["on"] = bool(d["on"])
        if d.get("reset"):
            S["trial"]["rows"] = []
    return jsonify(ok=True)


@app.post("/api/settings")
def settings():
    d = request.get_json(force=True)
    with lock:
        if "source" in d and d["source"] != S["source"]:
            # a new input needs its own healthy reference
            S["baseline"] = simulate("healthy", temp_c=32, rng=rng) if d["source"] == "sim" else None
            S["curve"], S["result"] = None, None
        for k in ("source", "phone", "site", "alert_id", "sms_auto", "solarfleet_url", "oled"):
            if k in d:
                S[k] = d[k]
        for k in ("fault", "severity", "live"):
            if k in d:
                S["sim"][k] = d[k]
        if d.get("live") and S["source"] == "sim":
            # healthy reference at today's temperature, so heat alone doesn't look like a fault
            S["baseline"] = simulate("healthy", G=1.0, temp_c=sensors_to_sim()[4], rng=rng)
    return jsonify(ok=True)


@app.post("/api/sweep")
def sweep():
    """Take one curve from the current source and diagnose it."""
    d = request.get_json(silent=True) or {}
    with lock:
        if S["source"] == "sim":
            r = run_diagnosis(make_sim_curve(d.get("fault"), d.get("severity")), "sim")
        elif S["source"] == "esp":
            ok = esp_send("SWEEP")
            return jsonify(ok=ok, note="sweep requested from ESP; result arrives when it replies")
        else:
            pts = sorted(S["manual_points"])
            if len(pts) < 4:
                return jsonify(ok=False, error="capture at least 4 load points first"), 400
            v, i = zip(*pts)
            g = S["sensors"].get("light") if S["sensors"] else None
            r = run_diagnosis(dict(v=list(v), i=list(i), G=g, temp=S["sensors"].get("temp_c")), "manual")
    return jsonify(ok=True, result=r)


@app.post("/api/baseline")
def baseline():
    """Save the current curve (or a fresh healthy one) as the healthy reference."""
    with lock:
        if S["source"] == "sim":
            S["baseline"] = simulate("healthy", G=1.0, temp_c=sensors_to_sim()[4], rng=rng)
        elif S["curve"] is not None:
            S["baseline"] = S["curve"]
        else:
            S["baseline"] = None  # next curve becomes the baseline
        S["result"] = dict(fault="baseline", label="Healthy reference saved",
                           why="Faults are now judged against this curve.", fix="",
                           confidence=1.0, power_loss_pct=0, rupees_per_year=0, method="")
    return jsonify(ok=True)


@app.post("/api/manual/point")
def manual_point():
    """Record one (V, I) point. Body: {"r_ohm": 10} (I = V/R, V from ESP) or {"v":..,"i":..}."""
    d = request.get_json(force=True)
    with lock:
        if "v" in d and "i" in d:
            v, i = float(d["v"]), float(d["i"])
        else:
            s = S["sensors"]
            if not s or "v_panel" not in s:
                return jsonify(ok=False, error="no voltage reading from ESP yet"), 400
            v = float(s["v_panel"])
            r = d.get("r_ohm")
            if r in (None, "", "open", "inf"):
                i = 0.0
            elif "i_a" in s and d.get("use_sensor_current"):
                i = float(s["i_a"])
            else:
                i = v / float(r)
        S["manual_points"].append((v, i))
    return jsonify(ok=True, v=v, i=i, n=len(S["manual_points"]))


@app.post("/api/manual/clear")
def manual_clear():
    with lock:
        S["manual_points"] = []
    return jsonify(ok=True)


@app.post("/api/sms")
def sms():
    with lock:
        r = S["result"]
        if not r or r.get("fault") in (None, "baseline"):
            return jsonify(ok=False, error="no diagnosis yet"), 400
        ok = send_sms(r)
    return jsonify(ok=ok, text=sms_text(r))


def report_solarfleet(r, status="diagnosed"):
    """Close the loop: send the diagnosis (or the confirmed repair) to the SolarFleet alert."""
    payload = dict(alert_id=S["alert_id"], site=S["site"], status=status, diagnosis=r["fault"],
                   label=r["label"], confidence=r["confidence"], fix=r["fix"],
                   power_loss_pct=r["power_loss_pct"], rupees_per_year=r["rupees_per_year"],
                   stats=r.get("stats"), after_clean=r.get("after_clean"),
                   source=r.get("source"), at=time.time())
    url = S["solarfleet_url"]
    log(f"SolarFleet {status}: {r['label']}")
    if not url:
        return dict(ok=True, sent=False, payload=payload)
    try:
        req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=5) as resp:
            return dict(ok=True, sent=True, status=resp.status, payload=payload)
    except Exception as e:
        return dict(ok=False, sent=False, error=str(e), payload=payload)


@app.post("/api/solarfleet")
def solarfleet():
    with lock:
        r = S["result"]
        if not r or r.get("fault") in (None, "baseline"):
            return jsonify(ok=False, error="no diagnosis yet"), 400
    out = report_solarfleet(r, "resolved" if r["fault"] == "healthy" and r.get("after_clean") else "diagnosed")
    return jsonify(out), (200 if out["ok"] else 502)


@app.post("/api/clean")
def clean():
    """Run the wiper, then sweep again and compare (closes the alert if it's healthy now)."""
    with lock:
        r = S["result"]
        if r and r.get("stats"):
            S["pending_clean"] = r
        if S.get("cmd_port") in ports:
            esp_send("CLEAN|1")
            return jsonify(ok=True, note="wiper running; re-test follows automatically")
        if S["source"] != "sim":
            return jsonify(ok=False, error="ESP not connected"), 400
        S["sim"]["fault"] = "healthy"          # simulator: cleaning removes the dirt
        rr = run_diagnosis(make_sim_curve(), "sim")
    return jsonify(ok=True, result=rr)


@app.route("/api/cam.jpg")
def cam_jpg():
    """Latest webcam frame of the panel (USB webcam on the Pi). 404 if there is no camera."""
    with cam["lock"]:
        if time.time() - cam["at"] > 0.5:
            jpg = None
            try:
                import cv2
                if cam["cap"] is None:
                    cam["cap"] = cv2.VideoCapture(0)
                    cam["cap"].set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                ok, frame = cam["cap"].read()
                if ok:
                    jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 70])[1].tobytes()
            except Exception:
                jpg = None
            cam["last"], cam["at"] = jpg, time.time()
        jpg = cam["last"]
    if not jpg:
        return ("no camera", 404)
    return app.response_class(jpg, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})


def live_loop():
    """In live simulator mode, sweep every 1.5 s even with no browser open (OLED keeps updating)."""
    while True:
        time.sleep(1.5)
        try:
            with lock:
                if S["source"] == "sim" and S["sim"]["live"] and S["pending_clean"] is None:
                    run_diagnosis(make_sim_curve(), "sim")
        except Exception as e:
            log(f"live loop: {e}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--serial", default=None, help="serial port of the ESP, or 'auto'")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--source", default=None, choices=["sim", "manual", "esp"],
                    help="starting input; default esp when --serial is given")
    a = ap.parse_args()
    if not dx.load_model():
        try:
            print("training the fault model on simulated curves (about 30-90 s on a Pi)...")
            dx.train()
            dx._model = None
        except ImportError:
            print("scikit-learn not installed: using physics rules only")
    if a.serial:
        S["source"] = a.source or "esp"
    elif a.source:
        S["source"] = a.source
    if a.serial:
        threading.Thread(target=serial_thread, args=(a.serial, a.baud), daemon=True).start()
    with lock:
        # simulator: a simulated healthy reference; tester: the first real sweep becomes the reference
        S["baseline"] = simulate("healthy", temp_c=32, rng=rng) if S["source"] == "sim" else None
    threading.Thread(target=live_loop, daemon=True).start()
    print(f"PV Doctor running: http://0.0.0.0:{a.port}")
    app.run(host="0.0.0.0", port=a.port, threaded=True)


if __name__ == "__main__":
    main()
