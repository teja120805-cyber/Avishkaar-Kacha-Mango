#!/usr/bin/env python3
"""
SolarFleet Edge: string monitoring that runs on a Raspberry Pi at the site.

  * reads inverter data as JSON lines over Wi-Fi (UDP port 5005) and/or USB (from the ESP32-S3
    gateway, or the WROOM plugged in directly), or makes its own data with --sim.
    A reading that arrives both ways is only counted once.
  * compares every string with the other strings on the same inverter and raises
    an alert when one is weak, open, or when the inverter stops answering
  * stores readings and alerts in SQLite on the Pi, so nothing is lost offline
  * uploads to SolarFleet when it can reach it, and sends the backlog after an outage
  * serves a local dashboard on http://<pi>:8080
  * optional hardware on the Pi: SSD1306 OLED (I2C), 8x8 MAX7219 matrix (SPI), piezo alarm on GPIO18

Run:  python3 edge.py                  (auto-detects /dev/ttyACM* or /dev/ttyUSB*)
      python3 edge.py --sim            (no hardware: built-in simulated inverter)
      python3 edge.py --port /dev/ttyACM0 --url http://192.168.1.20:8000/api/edge/ingest

Only needs pyserial (already on Raspberry Pi OS; otherwise: pip install pyserial).
"""
import argparse
import glob
import json
import math
import os
import random
import sqlite3
import statistics
import threading
import time
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- detection settings
WEAK_BELOW = 0.85      # string makes less than 85 % of its normal share -> weak
OPEN_BELOW = 0.10      # less than 10 % -> open circuit (fuse, connector, cable)
CLEAR_ABOVE = 0.93     # back above 93 % -> alert clears
CONFIRM_SAMPLES = 3    # how many readings in a row before raising or clearing
MIN_MEDIAN_A = 0.5     # below this the sun is too low to judge (dawn, dusk, night)
COMM_TIMEOUT_S = 10    # no data for this long -> inverter offline alert
PIEZO_GPIO = 18        # BCM numbering: physical pin 12

ALERT_HOOKS = []       # functions called with each new or escalated alert (the piezo uses this)


class Store:
    """SQLite on the Pi. Every row has a 'synced' flag; the uploader sends rows with synced=0."""

    def __init__(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        with self.lock:
            self.db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS readings(
                id INTEGER PRIMARY KEY AUTOINCREMENT, uid TEXT, ts REAL, inverter TEXT,
                data TEXT, synced INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS alerts(
                id TEXT PRIMARY KEY, ts REAL, inverter TEXT, string INTEGER, type TEXT,
                severity TEXT, message TEXT, ratio REAL, lost_w REAL, status TEXT,
                cleared_ts REAL, updated_ts REAL, synced INTEGER DEFAULT 0);
            CREATE INDEX IF NOT EXISTS r_sync ON readings(synced);
            """)
            # Alerts left open by a previous run cannot be tracked any more: close them (they reopen if still true).
            now = time.time()
            self.db.execute("UPDATE alerts SET status='cleared', cleared_ts=?, updated_ts=?, synced=0, "
                            "message=message || ' (closed when the edge app restarted)' WHERE status='open'",
                            (now, now))
            self.db.commit()

    def add_reading(self, r):
        with self.lock:
            self.db.execute("INSERT INTO readings(uid, ts, inverter, data) VALUES(?,?,?,?)",
                            (r["uid"], r["ts"], r["inverter_id"], json.dumps(r)))
            self.db.commit()

    def upsert_alert(self, a):
        with self.lock:
            self.db.execute("""INSERT INTO alerts(id, ts, inverter, string, type, severity, message, ratio,
                                   lost_w, status, cleared_ts, updated_ts, synced)
                               VALUES(:id,:ts,:inverter_id,:string,:type,:severity,:message,:ratio,
                                   :lost_w,:status,:cleared_ts,:updated_ts,0)
                               ON CONFLICT(id) DO UPDATE SET type=excluded.type, severity=excluded.severity,
                                   message=excluded.message, ratio=excluded.ratio, lost_w=excluded.lost_w,
                                   status=excluded.status, cleared_ts=excluded.cleared_ts,
                                   updated_ts=excluded.updated_ts, synced=0""", a)
            self.db.commit()

    def unsynced(self, max_readings=300):
        with self.lock:
            al = self.db.execute("SELECT id, ts, inverter, string, type, severity, message, ratio, lost_w, "
                                 "status, cleared_ts, updated_ts FROM alerts WHERE synced=0").fetchall()
            rd = self.db.execute("SELECT id, data FROM readings WHERE synced=0 ORDER BY id LIMIT ?",
                                 (max_readings,)).fetchall()
        keys = ["id", "ts", "inverter_id", "string", "type", "severity", "message", "ratio", "lost_w",
                "status", "cleared_ts", "updated_ts"]
        alerts = [dict(zip(keys, row)) for row in al]
        return alerts, [row[0] for row in rd], [json.loads(row[1]) for row in rd]

    def mark_synced(self, alerts, reading_ids):
        with self.lock:
            for a in alerts:  # only if it did not change again while we were uploading
                self.db.execute("UPDATE alerts SET synced=1 WHERE id=? AND updated_ts=?", (a["id"], a["updated_ts"]))
            self.db.executemany("UPDATE readings SET synced=1 WHERE id=?", [(i,) for i in reading_ids])
            self.db.commit()

    def counts(self):
        with self.lock:
            r = self.db.execute("SELECT COUNT(*) FROM readings WHERE synced=0").fetchone()[0]
            a = self.db.execute("SELECT COUNT(*) FROM alerts WHERE synced=0").fetchone()[0]
            total = self.db.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
        return r, a, total

    def recent_alerts(self, n=15):
        with self.lock:
            rows = self.db.execute("SELECT id, ts, inverter, string, type, severity, message, status, cleared_ts, "
                                   "synced FROM alerts ORDER BY updated_ts DESC LIMIT ?", (n,)).fetchall()
        keys = ["id", "ts", "inverter_id", "string", "type", "severity", "message", "status", "cleared_ts", "synced"]
        return [dict(zip(keys, row)) for row in rows]


class StringState:
    def __init__(self):
        self.baseline = 1.0      # this string's normal share vs the median (learned, starts at 1.0)
        self.state = "ok"        # ok | weak | open
        self.bad_run = 0
        self.good_run = 0
        self.alert = None        # open alert dict, if any


class Detector:
    """Peer comparison: each string's current divided by the median of all strings on the inverter.
    A cloud drops every string together, so the ratio stays near 1 and nothing alarms. A dirty,
    shaded or broken string drops alone, so its ratio falls."""

    def __init__(self, store):
        self.store = store
        self.inverters = {}   # inverter_id -> {"strings": [StringState], "last_seen": ts, "comm_alert": dict}
        self.latest = {}      # inverter_id -> last analysed reading (for the dashboard)
        import collections
        self._seen = collections.deque(maxlen=50)
        self.lock = threading.Lock()

    def _new_alert(self, inv, string, typ, severity, message, ratio=None, lost_w=None):
        now = time.time()
        a = dict(id=str(uuid.uuid4()), ts=now, inverter_id=inv, string=string, type=typ, severity=severity,
                 message=message, ratio=ratio, lost_w=lost_w, status="open", cleared_ts=None, updated_ts=now)
        self.store.upsert_alert(a)
        print(f"[ALERT] {inv} {message}")
        for hook in ALERT_HOOKS:
            hook(a)
        return a

    def _update_alert(self, a, **kw):
        a.update(kw, updated_ts=time.time())
        self.store.upsert_alert(a)

    def feed(self, msg):
        inv = msg.get("inv", "INV-01")
        now = time.time()
        if "seq" in msg:  # same reading over Wi-Fi and USB: keep the first copy only
            key = (inv, msg.get("src"), msg["seq"])
            if key in self._seen:
                return
            self._seen.append(key)
        with self.lock:
            info = self.inverters.setdefault(inv, {"strings": [], "last_seen": now, "comm_alert": None})
            if "err" in msg:  # gateway is alive but the inverter did not answer: not counted as data
                info["last_err"] = msg["err"]
                return
            info["last_seen"] = now
            if info["comm_alert"]:
                self._update_alert(info["comm_alert"], status="cleared", cleared_ts=now)
                print(f"[CLEAR] {inv} answering again")
                info["comm_alert"] = None
            currents = [float(x) for x in msg.get("i", [])]
            volts = [float(x) for x in msg.get("v", [])]
            n = len(currents)
            if n < 3:
                return  # need at least 3 strings to compare
            while len(info["strings"]) < n:
                info["strings"].append(StringState())
            med = statistics.median(currents)
            low_light = med < MIN_MEDIAN_A
            strings_out = []
            for k in range(n):
                s = info["strings"][k]
                raw = currents[k] / med if med > 0 else 0.0
                ratio = raw / s.baseline
                lost_w = max(0.0, med * s.baseline - currents[k]) * (volts[k] if k < len(volts) else 0)
                if not low_light:
                    self._step(inv, k + 1, s, ratio, lost_w)
                    if s.state == "ok" and 0.9 < raw < 1.1:
                        s.baseline += 0.02 * (raw - s.baseline)  # slowly learn each string's normal share
                strings_out.append(dict(n=k + 1, v=volts[k] if k < len(volts) else None, i=currents[k],
                                        p=round(currents[k] * (volts[k] if k < len(volts) else 0)),
                                        ratio=round(ratio, 3), state=s.state, lost_w=round(lost_w)))
            reading = dict(uid=f"{inv}-{msg.get('src', '?')}-{msg.get('seq', 0)}-{int(now * 1000)}", ts=now,
                           inverter_id=inv, source=msg.get("src"), status=msg.get("status"),
                           irradiance=msg.get("irr"), temp_c=msg.get("temp"), median_a=round(med, 2),
                           low_light=low_light, strings=strings_out)
            self.latest[inv] = reading
        self.store.add_reading(reading)

    def _step(self, inv, n, s, ratio, lost_w):
        target = "open" if ratio < OPEN_BELOW else "weak" if ratio < WEAK_BELOW else None
        if target:
            s.good_run = 0
            s.bad_run += 1
            if s.bad_run >= CONFIRM_SAMPLES and s.state != target:
                pct = round(ratio * 100)
                if target == "open":
                    msg = f"String {n} carries no current. Check its fuse, connectors and cable."
                    sev = "critical"
                else:
                    msg = (f"String {n} is producing {pct}% of what the other strings make "
                           f"(about {lost_w / 1000:.1f} kW lost). Check for dirt, shading or damaged panels.")
                    sev = "warning"
                if s.alert:  # escalate or de-escalate the existing alert
                    self._update_alert(s.alert, type=f"string_{target}", severity=sev, message=msg,
                                       ratio=round(ratio, 3), lost_w=round(lost_w))
                    print(f"[ALERT] {inv} {msg}")
                    for hook in ALERT_HOOKS:
                        hook(s.alert)
                else:
                    s.alert = self._new_alert(inv, n, f"string_{target}", sev, msg, round(ratio, 3), round(lost_w))
                s.state = target
        elif ratio > CLEAR_ABOVE:
            s.bad_run = 0
            s.good_run += 1
            if s.state != "ok" and s.good_run >= CONFIRM_SAMPLES:
                if s.alert:
                    self._update_alert(s.alert, status="cleared", cleared_ts=time.time())
                    print(f"[CLEAR] {inv} string {n} back to normal")
                s.alert, s.state = None, "ok"
        else:
            s.bad_run = 0  # in the grey zone: keep current state

    def check_comm(self):
        now = time.time()
        with self.lock:
            for inv, info in self.inverters.items():
                if info["comm_alert"] is None and now - info["last_seen"] > COMM_TIMEOUT_S:
                    why = info.get("last_err", "no data")
                    info["comm_alert"] = self._new_alert(
                        inv, None, "comm_lost", "critical",
                        f"Inverter {inv} stopped answering ({why}). Check the RS485 cable and inverter power.")


# ---------------------------------------------------------------- inputs
def serial_reader(port_arg, baud, detector, status):
    import serial  # pyserial
    while True:
        ports = [port_arg] if port_arg else sorted(glob.glob("/dev/ttyACM*") + glob.glob("/dev/ttyUSB*"))
        if not ports:
            status["input"] = "no USB board found"
            time.sleep(2)
            continue
        port = ports[0]
        try:
            with serial.Serial(port, baud, timeout=1) as ser:
                status["input"] = f"reading {port}"
                print(f"[INPUT] reading {port}")
                while True:
                    line = ser.readline().decode("utf-8", "replace").strip()
                    if not line:
                        continue
                    if line.startswith("{"):
                        try:
                            detector.feed(json.loads(line))
                        except (ValueError, TypeError) as e:
                            print(f"[INPUT] bad line ignored: {line[:80]} ({e})")
                    elif line.startswith("#"):
                        print(f"[BOARD] {line[1:].strip()}")
        except Exception as e:  # unplugged, permission, etc. Keep retrying.
            status["input"] = f"{port}: {e}"
            print(f"[INPUT] {port}: {e}; retrying")
            time.sleep(2)


def udp_reader(port, detector, status):
    import socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("0.0.0.0", port))
    print(f"[WIFI] listening for the gateway on UDP port {port}")
    senders = set()
    while True:
        data, addr = sock.recvfrom(2048)
        if addr[0] not in senders:
            senders.add(addr[0])
            print(f"[WIFI] receiving data from {addr[0]}")
            status["wifi_input"] = f"Wi-Fi from {addr[0]}"
        status["wifi_last"] = time.time()
        for line in data.decode("utf-8", "replace").splitlines():
            line = line.strip()
            if line.startswith("{"):
                try:
                    detector.feed(json.loads(line))
                except (ValueError, TypeError) as e:
                    print(f"[WIFI] bad packet ignored: {line[:80]} ({e})")


class Sim:
    """Same data the WROOM produces, for testing without hardware. Controlled from the dashboard."""

    def __init__(self, n=6):
        self.n, self.fault, self.open, self.cloud_until, self.seq = n, 0, False, 0, 0
        self.mismatch = [1.0, 0.985, 1.012, 0.995, 1.006, 0.978][:n]
        self.offline_until = 0

    def command(self, c):
        if c == "normal":
            self.fault, self.open = 0, False
        elif c == "cloud":
            self.cloud_until = time.time() + 20
        elif c == "comm":
            self.offline_until = time.time() + 15
        elif c[:4] in ("weak", "open") and c[4:].isdigit():
            self.fault, self.open = int(c[4:]), c.startswith("open")

    def sample(self):
        t = time.time()
        irr = 860 + 60 * math.sin(t / 90) + random.uniform(-8, 8)
        if t < self.cloud_until:
            irr *= 1 - 0.55 * math.sin((1 - (self.cloud_until - t) / 20) * math.pi)
        temp = 38 + irr / 100
        v, i = [], []
        for k in range(self.n):
            ik = 9.2 * irr / 1000 * self.mismatch[k] * (1 + random.uniform(-0.01, 0.01))
            vk = 385 - (temp - 25) * 0.9 + random.uniform(-1.5, 1.5)
            if self.fault == k + 1:
                ik, vk = (0.0, 452.0) if self.open else (ik * 0.58, vk * 0.97)
            v.append(round(vk, 1))
            i.append(round(ik, 2))
        self.seq += 1
        return dict(src="sim", inv="INV-01", seq=self.seq, status=1, irr=round(irr), temp=round(temp, 1), v=v, i=i)


def sim_reader(sim, detector, status, period):
    status["input"] = "SIMULATED inverter (--sim)"
    while True:
        if time.time() < sim.offline_until:
            detector.feed(dict(src="sim", inv="INV-01", err="timeout"))
        else:
            detector.feed(sim.sample())
        time.sleep(period)


# ---------------------------------------------------------------- uplink
def uploader(store, cfg, status):
    while True:
        time.sleep(cfg.sync_every)
        if status["outage_demo"]:
            status["uplink"] = "offline (outage switch on)"
            continue
        alerts, ids, readings = store.unsynced()
        if not alerts and not readings:
            status["uplink"] = "online" if status.get("last_ok") else "idle"
            continue
        body = json.dumps(dict(site_id=cfg.site, edge_id=cfg.edge, sent_at=time.time(),
                               alerts=alerts, readings=readings)).encode()
        req = urllib.request.Request(cfg.url, data=body, method="POST",
                                     headers={"Content-Type": "application/json", "X-API-Key": cfg.key})
        try:
            with urllib.request.urlopen(req, timeout=4) as resp:
                if 200 <= resp.status < 300:
                    store.mark_synced(alerts, ids)
                    status["uplink"], status["last_ok"] = "online", time.time()
                    if len(readings) > 20:
                        print(f"[UPLINK] sent backlog: {len(readings)} readings, {len(alerts)} alerts")
                    continue
                status["uplink"] = f"error HTTP {resp.status}"
        except urllib.error.HTTPError as e:
            status["uplink"] = f"error HTTP {e.code}"
        except Exception as e:
            status["uplink"] = "offline (cannot reach SolarFleet)"
            if status.get("_last_print") != "offline":
                print(f"[UPLINK] offline: {e}. Storing on the Pi and retrying.")
        status["_last_print"] = "offline" if status["uplink"].startswith("offline") else ""


# ---------------------------------------------------------------- OLED (optional)
def oled_loop(detector, store, status):
    try:
        from luma.core.interface.serial import i2c
        from luma.core.render import canvas
        from luma.oled.device import ssd1306
        dev = ssd1306(i2c(port=1, address=0x3C))
    except Exception as e:
        print(f"[OLED] not used ({e.__class__.__name__}: {e})")
        return
    print("[OLED] showing status on SSD1306")
    while True:
        q, qa, _ = store.counts()
        with detector.lock:
            bad = [(inv, s) for inv, r in detector.latest.items() for s in r["strings"] if s["state"] != "ok"]
            comm = [inv for inv, i in detector.inverters.items() if i["comm_alert"]]
        up = status["uplink"]
        with canvas(dev) as d:
            d.text((0, 0), "SolarFleet Edge", fill="white")
            if comm:
                d.text((0, 16), f"{comm[0]} NO DATA", fill="white")
            elif bad:
                inv, s = bad[0]
                d.text((0, 16), f"STRING {s['n']} {s['state'].upper()}", fill="white")
                d.text((0, 28), f"{round(s['ratio'] * 100)}% of normal", fill="white")
            else:
                d.text((0, 16), "All strings OK", fill="white")
            d.text((0, 44), "Cloud: " + ("ONLINE" if up == "online" else "OFFLINE"), fill="white")
            d.text((0, 54), f"Saved, to send: {q + qa}", fill="white")
        time.sleep(1)


# ---------------------------------------------------------------- matrix (optional)
def matrix_loop(detector, store, status):
    """8x8 MAX7219: columns 0-5 = string bars, column 7 = internet light."""
    try:
        from luma.core.interface.serial import spi, noop
        from luma.core.render import canvas
        from luma.led_matrix.device import max7219
        dev = max7219(spi(port=0, device=0, gpio=noop()), cascaded=1, block_orientation=0)
        dev.contrast(40)
    except Exception as e:
        print(f"[MATRIX] not used ({e.__class__.__name__}: {e})")
        return
    print("[MATRIX] showing string bars on MAX7219")
    blink = False
    while True:
        blink = not blink
        with detector.lock:
            r = next(iter(detector.latest.values()), None)
        q, qa, _ = store.counts()
        online = status["uplink"] == "online"
        with canvas(dev) as d:
            if r:
                for s in r["strings"][:6]:
                    x = s["n"] - 1
                    if s["state"] != "ok" and blink:
                        continue  # a faulty string's column blinks
                    h = max(1, min(8, round(s["ratio"] * 7)))  # 100 % = 7 rows; an open string shows one dot
                    d.line((x, 7, x, 8 - h), fill="white")
            if online:
                if blink:
                    d.point((7, 0), fill="white")
            elif q + qa > 0:
                d.line((7, 0, 7, 7), fill="white")  # offline and saving: full column
        time.sleep(0.5)


# ---------------------------------------------------------------- piezo alarm (optional)
def setup_piezo():
    try:
        from gpiozero import PWMOutputDevice
        pz = PWMOutputDevice(PIEZO_GPIO, frequency=2700, initial_value=0)
    except Exception as e:
        print(f"[PIEZO] not used ({e.__class__.__name__}: {e})")
        return
    import queue
    jobs = queue.Queue()

    def worker():
        while True:
            pattern = jobs.get()
            for on, off in pattern:
                pz.value = 0.5
                time.sleep(on)
                pz.value = 0
                time.sleep(off)

    def on_alert(a):
        jobs.put([(0.6, 0.25)] * 3 if a["severity"] == "critical" else [(0.15, 0.15)] * 2)

    threading.Thread(target=worker, daemon=True).start()
    ALERT_HOOKS.append(on_alert)
    jobs.put([(0.05, 0.05)])  # tiny chirp at start-up = piezo wired correctly
    print(f"[PIEZO] alarm on GPIO{PIEZO_GPIO} (physical pin 12)")


# ---------------------------------------------------------------- local dashboard
def make_handler(detector, store, status, sim):
    page = open(os.path.join(HERE, "dashboard.html"), "rb").read()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                return self._send(200, page, "text/html; charset=utf-8")
            if self.path == "/api/state":
                q, qa, total = store.counts()
                with detector.lock:
                    latest = list(detector.latest.values())
                    comm = {inv: bool(i["comm_alert"]) for inv, i in detector.inverters.items()}
                st = {k: v for k, v in status.items() if not k.startswith("_")}
                body = dict(status=st, queued_readings=q, queued_alerts=qa, stored_readings=total,
                            inverters=latest, comm_lost=comm, alerts=store.recent_alerts(), sim=sim is not None,
                            now=time.time())
                return self._send(200, json.dumps(body).encode())
            self._send(404, b'{"error":"not found"}')

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            data = json.loads(self.rfile.read(n) or b"{}")
            if self.path == "/api/outage":
                status["outage_demo"] = bool(data.get("on"))
                print(f"[DEMO] outage switch {'ON' if status['outage_demo'] else 'OFF'}")
                return self._send(200, b'{"ok":true}')
            if self.path == "/api/sim" and sim:
                sim.command(str(data.get("cmd", "")))
                return self._send(200, b'{"ok":true}')
            self._send(404, b'{"error":"not found"}')

    return H


def main():
    p = argparse.ArgumentParser(description="SolarFleet edge string monitor")
    p.add_argument("--port", default=os.environ.get("EDGE_SERIAL_PORT"), help="serial port (default: auto)")
    p.add_argument("--baud", type=int, default=115200)
    p.add_argument("--sim", action="store_true", help="use a built-in simulated inverter instead of USB")
    p.add_argument("--sim-period", type=float, default=2.0)
    p.add_argument("--url", default=os.environ.get("SOLARFLEET_URL", "http://192.168.1.20:8000/api/edge/ingest"),
                   help="SolarFleet ingest URL")
    p.add_argument("--key", default=os.environ.get("SOLARFLEET_KEY", "demo-key"))
    p.add_argument("--site", default=os.environ.get("SITE_ID", "SITE-001"))
    p.add_argument("--edge", default=os.environ.get("EDGE_ID", "PI-EDGE-01"))
    p.add_argument("--db", default=os.path.join(HERE, "data", "edge.db"))
    p.add_argument("--http", type=int, default=8080, help="local dashboard port")
    p.add_argument("--sync-every", type=float, default=3.0)
    p.add_argument("--no-piezo", action="store_true", help="keep quiet (no beeps)")
    p.add_argument("--udp-port", type=int, default=5005, help="Wi-Fi input port (0 = off)")
    p.add_argument("--no-usb", action="store_true", help="don't look for a USB board (Wi-Fi only)")
    cfg = p.parse_args()

    store = Store(cfg.db)
    det = Detector(store)
    status = {"input": "starting", "uplink": "starting", "outage_demo": False, "url": cfg.url,
              "site": cfg.site, "edge": cfg.edge}
    sim = Sim() if cfg.sim else None

    if sim:
        threading.Thread(target=sim_reader, args=(sim, det, status, cfg.sim_period), daemon=True).start()
    else:
        if not cfg.no_usb:
            threading.Thread(target=serial_reader, args=(cfg.port, cfg.baud, det, status), daemon=True).start()
        else:
            status["input"] = "USB off (--no-usb)"
        if cfg.udp_port:
            threading.Thread(target=udp_reader, args=(cfg.udp_port, det, status), daemon=True).start()
    threading.Thread(target=uploader, args=(store, cfg, status), daemon=True).start()
    threading.Thread(target=oled_loop, args=(det, store, status), daemon=True).start()
    threading.Thread(target=matrix_loop, args=(det, store, status), daemon=True).start()
    if not cfg.no_piezo:
        setup_piezo()

    def comm_watch():
        while True:
            det.check_comm()
            time.sleep(1)
    threading.Thread(target=comm_watch, daemon=True).start()

    print(f"[EDGE] dashboard on http://0.0.0.0:{cfg.http}  |  uploading to {cfg.url}")
    ThreadingHTTPServer(("0.0.0.0", cfg.http), make_handler(det, store, status, sim)).serve_forever()


if __name__ == "__main__":
    main()
