"""
PV Doctor - turn an I-V curve into a diagnosis.

1. Extract physics features (Isc, Voc, Pmax, fill factor, series/shunt slopes,
   number of power peaks, curve shape) and compare them with a healthy baseline.
2. A random forest trained on thousands of simulated curves picks the fault.
3. Physics rules give the plain-language reason, the fix and the energy loss.
Works without scikit-learn too (rules only).
"""
import os
import pickle
import numpy as np

from pvsim import simulate, FAULTS

MODEL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "model.pkl")
SHAPE_X = np.linspace(0.05, 0.95, 10)

LABELS = {
    "healthy": "Healthy",
    "soiling": "Soiling / dust",
    "partial_shading": "Partial shading",
    "series_resistance": "High series resistance",
    "bypass_diode_short": "Shorted bypass diode",
}
FIXES = {
    "healthy": "No action needed. Output matches the healthy reference.",
    "soiling": "Clean the panel with water and a soft cloth. Schedule cleaning every 2-3 weeks in dusty months.",
    "partial_shading": "Find and remove the shade (tree branch, water tank, wire, bird droppings). If nothing shades it, inspect for a cracked cell.",
    "series_resistance": "Check MC4 connectors, cable joints and the junction box for loose or corroded contacts.",
    "bypass_diode_short": "Replace the failed bypass diode in the junction box (one cell group is being skipped).",
}


# ---------------------------------------------------------------- features
def curve_stats(v, i):
    v, i = np.asarray(v, float), np.asarray(i, float)
    o = np.argsort(v)
    v, i = v[o], i[o]
    # Voc: where current falls to ~0 (or the highest voltage seen)
    voc = v[-1]
    small = np.where(i < 0.01 * max(i.max(), 1e-9))[0]
    if small.size:
        voc = v[small[0]]
    voc = max(voc, 1e-6)
    # Isc: extrapolate the first 10% of the curve back to 0 V
    lowv = v < 0.1 * voc
    if lowv.sum() >= 3 and np.ptp(v[lowv]) > 0.03 * voc:
        k, b = np.polyfit(v[lowv], i[lowv], 1)
        # a short extrapolation only: never more than 3% above the highest current measured
        isc = float(np.clip(b, np.median(i[lowv]), i[lowv].max() * 1.03))
    elif lowv.sum() >= 1:
        # points bunched at one voltage (a transistor load in saturation): their median is Isc
        isc = float(np.median(i[lowv]))
    else:
        isc = i[0]
    isc = max(isc, 1e-6)
    p = v * i
    j = int(np.argmax(p))
    pmp, vmp, imp = p[j], v[j], i[j]
    ff = pmp / (voc * isc)
    # slope near Voc -> series resistance; slope near Isc -> shunt resistance
    hv = (v > 0.85 * voc) & (v <= voc)
    if hv.sum() < 3:              # sparse manual curves: use the last 3 points up to Voc
        idx = np.where(v <= voc)[0][-3:]
        hv = np.zeros_like(v, bool); hv[idx] = True
    rs = (-np.polyfit(i[hv], v[hv], 1)[0]) if hv.sum() >= 3 and np.ptp(i[hv]) > 0 else 0.0
    lv = v < 0.25 * voc
    if lv.sum() < 3:
        lv = np.zeros_like(v, bool); lv[:3] = True
    rsh_slope = (-np.polyfit(v[lv], i[lv], 1)[0]) if lv.sum() >= 3 else 0.0
    # number of local power peaks (shading with bypass diodes makes 2+)
    ps = np.convolve(p, np.ones(5) / 5, mode="same")
    peaks = [k for k in range(2, len(ps) - 2)
             if ps[k] >= ps[k - 2:k + 3].max() and ps[k] > 0.15 * pmp]
    merged = []
    for k in peaks:
        if not merged or v[k] - v[merged[-1]] > 0.12 * voc:
            merged.append(k)
    # if two peaks are separated by a real valley, count them
    n_peaks = 1
    for a, b in zip(merged, merged[1:]):
        if ps[a:b].min() < 0.93 * min(ps[a], ps[b]):
            n_peaks += 1
    return dict(v=v, i=i, voc=voc, isc=isc, pmp=pmp, vmp=vmp, imp=imp, ff=ff,
                rs=rs, rsh_slope=rsh_slope, n_peaks=n_peaks)


def features(curve, base):
    """curve/base: dicts with v, i, G (irradiance, any unit) and temp (deg C or None)."""
    c, b = curve_stats(curve["v"], curve["i"]), curve_stats(base["v"], base["i"])
    g = 1.0
    if curve.get("G") and base.get("G"):
        g = max(curve["G"] / base["G"], 0.05)
    dT = 0.0
    if curve.get("temp") is not None and base.get("temp") is not None:
        dT = curve["temp"] - base["temp"]
    voc_corr = c["voc"] / (1 - 0.0035 * dT)
    r0 = b["voc"] / b["isc"]
    shape_c = np.interp(SHAPE_X * b["voc"], c["v"], c["i"], right=0) / (b["isc"] * g)
    shape_b = np.interp(SHAPE_X * b["voc"], b["v"], b["i"], right=0) / b["isc"]
    f = [
        c["isc"] / (b["isc"] * g),
        voc_corr / b["voc"],
        c["pmp"] / (b["pmp"] * g),
        c["ff"] / b["ff"],
        (c["rs"] - b["rs"]) / r0,
        (c["rsh_slope"] - b["rsh_slope"]) * r0 / g,
        c["vmp"] / b["vmp"],
        c["imp"] / (b["imp"] * g),
        float(c["n_peaks"]),
    ] + list(shape_c - shape_b)
    return np.array(f), c, b


# ---------------------------------------------------------------- training
def make_dataset(n_per_class=600, seed=0):
    rng = np.random.default_rng(seed)
    X, y = [], []
    panels = [dict(cells_per_sub=18, n_sub=2, isc=1.2, voc=21.6),
              dict(cells_per_sub=12, n_sub=3, isc=1.2, voc=21.6),
              dict(cells_per_sub=10, n_sub=2, isc=0.33, voc=6.6),
              dict(cells_per_sub=20, n_sub=3, isc=9.5, voc=37.0)]
    for fault in FAULTS:
        for _ in range(n_per_class):
            panel = dict(panels[rng.integers(len(panels))])
            if rng.random() < 0.4:   # soft / low fill-factor modules and bench stand-ins
                panel.update(nvt=rng.uniform(0.031, 0.07), rs=rng.uniform(0.006, 0.04),
                             rsh=rng.uniform(8, 60))
            npts = int(rng.integers(8, 200)) if rng.random() < 0.7 else int(rng.integers(6, 16))
            G0 = rng.uniform(0.4, 1.0)
            T0 = rng.uniform(25, 45)
            base = simulate("healthy", G=G0, temp_c=T0, panel=panel, rng=rng, n_points=npts)
            G1 = G0 * rng.uniform(0.85, 1.15)
            T1 = T0 + rng.uniform(-4, 4)
            sev = rng.uniform(0.15, 1.0)
            cur = simulate(fault, sev, G=G1, temp_c=T1, panel=panel, rng=rng, n_points=npts)
            # irradiance sensor is noisy
            cur["G"] = G1 * rng.normal(1, 0.03)
            if rng.random() < 0.3:         # sometimes no temperature sensor
                cur["temp"] = base["temp"] = None
            X.append(features(cur, base)[0])
            y.append(fault)
    return np.array(X), np.array(y)


def train(path=MODEL_PATH, n_per_class=600, verbose=True):
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.model_selection import train_test_split
    from sklearn.metrics import accuracy_score, confusion_matrix
    X, y = make_dataset(n_per_class)
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.25, random_state=1, stratify=y)
    clf = RandomForestClassifier(n_estimators=200, min_samples_leaf=2, n_jobs=-1, random_state=0)
    clf.fit(Xtr, ytr)
    acc = accuracy_score(yte, clf.predict(Xte))
    if verbose:
        print(f"held-out accuracy on simulated curves: {acc:.3f}")
        print("labels:", list(clf.classes_))
        print(confusion_matrix(yte, clf.predict(Xte), labels=clf.classes_))
    clf.fit(X, y)
    with open(path, "wb") as fh:
        pickle.dump(dict(model=clf, acc=acc), fh)
    return clf, acc


_model = None


def load_model():
    global _model
    if _model is None and os.path.exists(MODEL_PATH):
        try:
            with open(MODEL_PATH, "rb") as fh:
                _model = pickle.load(fh)
        except Exception as e:  # wrong sklearn version etc.
            print("could not load model:", e)
    return _model


# ---------------------------------------------------------------- rules
def rule_based(f):
    isc_r, voc_r, pmp_r, ff_r, drs, drsh = f[:6]
    n_peaks = f[8]
    if voc_r < 0.8:
        return "bypass_diode_short", 0.85
    if n_peaks >= 2 or (drsh > 0.25 and ff_r < 0.9):
        return "partial_shading", 0.75
    if drs > 0.08 and ff_r < 0.93:
        return "series_resistance", 0.75
    if isc_r < 0.9 and ff_r > 0.9:
        return "soiling", 0.7
    if pmp_r > 0.92:
        return "healthy", 0.7
    return "partial_shading", 0.4


def diagnose(curve, base, rupees_per_kwh=7.0, system_kw=3.0, kwh_per_kw_year=1450):
    f, c, b = features(curve, base)
    model = load_model()
    if model:
        clf = model["model"]
        proba = clf.predict_proba([f])[0]
        k = int(np.argmax(proba))
        fault, conf = clf.classes_[k], float(proba[k])
        probs = {cl: round(float(p), 3) for cl, p in zip(clf.classes_, proba)}
        method = "physics features + random forest"
    else:
        fault, conf = rule_based(f)
        probs = {fault: conf}
        method = "physics rules"
    loss = float(np.clip(1 - f[2], 0, 1)) if fault != "healthy" else max(0.0, float(1 - f[2]))
    rupees = loss * system_kw * kwh_per_kw_year * rupees_per_kwh

    why = {
        "healthy": f"Power is {f[2]*100:.0f}% of the healthy reference (light-corrected).",
        "soiling": f"Current is down {100*(1-f[0]):.0f}% across the whole curve while the shape (fill factor {f[3]*100:.0f}%) stays normal: less light reaches every cell evenly.",
        "partial_shading": f"The curve has {int(f[8])} power peak(s) and a step/sag: a few cells get less light, so bypass diodes switch in. Power down {100*loss:.0f}%.",
        "series_resistance": f"The slope near open-circuit voltage flattened (extra resistance about {f[4]*100:.0f}% of the panel's V/I) and fill factor fell to {f[3]*100:.0f}% of normal.",
        "bypass_diode_short": f"Open-circuit voltage dropped to {f[1]*100:.0f}% of normal: one cell group is being skipped.",
    }[fault]
    return dict(
        fault=fault, label=LABELS[fault], confidence=round(conf, 3), probs=probs,
        why=why, fix=FIXES[fault], method=method,
        power_loss_pct=round(100 * loss, 1),
        rupees_per_year=round(rupees),
        loss_basis=f"if a {system_kw:g} kW rooftop lost this much: {kwh_per_kw_year} kWh/kW/yr at Rs {rupees_per_kwh:g}/kWh",
        stats=dict(voc=round(c["voc"], 3), isc=round(c["isc"], 3), pmax=round(c["pmp"], 3),
                   ff=round(c["ff"], 3), vmp=round(c["vmp"], 3), imp=round(c["imp"], 3),
                   peaks=int(c["n_peaks"])),
        base_stats=dict(voc=round(b["voc"], 3), isc=round(b["isc"], 3), pmax=round(b["pmp"], 3),
                        ff=round(b["ff"], 3)),
    )


if __name__ == "__main__":
    train()
