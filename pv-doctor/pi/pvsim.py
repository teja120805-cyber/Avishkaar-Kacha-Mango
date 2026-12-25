"""
PV Doctor - physics simulator for a solar module I-V curve.

Single-diode model per cell, with reverse-bias breakdown (Bishop model),
cells grouped into substrings that each have a bypass diode, like a real panel.
All currents are in units of the healthy cell short-circuit current (1.0 = Isc),
then scaled to the chosen panel rating.

Faults you can simulate:
  healthy, soiling, partial_shading, series_resistance, bypass_diode_short
"""
import numpy as np

FAULTS = ["healthy", "soiling", "partial_shading", "series_resistance", "bypass_diode_short"]

# A typical small "12 V" panel: 36 cells, 2 bypass diodes, ~20 W
DEFAULT_PANEL = dict(cells_per_sub=18, n_sub=2, isc=1.2, voc=21.6)


def _cell_v(I, IL, nvt=0.031, voc_cell=0.60, rs=0.006, rsh=60.0,
            a=2e-3, vbr=-5.5, m=3.28, iters=48):
    """Voltage of one cell for each current in I (vectorised bisection).
    I: (k,) array, IL: scalar photocurrent (1.0 = full sun)."""
    I0 = np.exp(-voc_cell / nvt)  # so Voc ~ voc_cell at IL = 1
    lo = np.full_like(I, vbr + 1e-3)
    hi = np.full_like(I, voc_cell + 0.2)

    def f(V):
        vd = V + I * rs
        shunt = vd / rsh * (1 + a * np.power(np.maximum(1 - vd / vbr, 1e-9), -m))
        return IL - I0 * (np.exp(np.minimum(vd / nvt, 60)) - 1) - shunt - I

    for _ in range(iters):
        mid = 0.5 * (lo + hi)
        pos = f(mid) > 0          # f decreases with V
        lo = np.where(pos, mid, lo)
        hi = np.where(pos, hi, mid)
    return 0.5 * (lo + hi)


def simulate(fault="healthy", severity=0.5, G=1.0, temp_c=30.0, panel=None,
             n_points=120, rng=None, noise=True, shaded_cells=None):
    """Return dict(v, i, G, temp) for one simulated sweep.
    severity in 0..1 controls how bad the fault is."""
    rng = rng or np.random.default_rng()
    p = dict(DEFAULT_PANEL, **(panel or {}))
    cps, nsub = p["cells_per_sub"], p["n_sub"]
    voc_cell = 0.60 - 0.0021 * (temp_c - 25)
    # cell "quality": soft, low fill-factor panels (or a bench stand-in) use bigger values
    cell = dict(nvt=p.get("nvt", 0.031), rs=p.get("rs", 0.006), rsh=p.get("rsh", 60.0))

    # photocurrent of every cell (normalised)
    IL = np.full((nsub, cps), G)
    r_add = 0.0
    shorted = np.zeros(nsub, bool)
    if fault == "soiling":
        IL *= 1 - (0.08 + 0.45 * severity)
    elif fault == "partial_shading":
        k = shaded_cells or int(rng.integers(1, 4))
        frac = 0.85 - 0.75 * severity          # light let through the shade
        sub = int(rng.integers(0, nsub))
        IL[sub, :k] *= frac
        if nsub > 1 and rng.random() < 0.25:   # sometimes a second substring partly shaded too
            IL[(sub + 1) % nsub, :1] *= min(1.0, frac + 0.3)
    elif fault == "series_resistance":
        # extra ohms, expressed relative to the module "Voc/Isc" (normalised ohms)
        r_add = (0.05 + 0.40 * severity) * (cps * nsub * 0.6)
    elif fault == "bypass_diode_short":
        if nsub > 1:
            shorted[int(rng.integers(0, nsub))] = True

    # current grid, dense just below each cell photocurrent (where the curve is steep)
    grid = [np.linspace(0, IL.max() * 1.3, 300)]
    for il in np.unique(IL):
        grid.append(il * (1 - np.logspace(-6, -0.7, 80)))
        grid.append(il * (1 + np.logspace(-6, -1.5, 20)))
    I = np.unique(np.clip(np.concatenate(grid), 0, None))
    V = np.zeros_like(I)
    cache = {}
    for s in range(nsub):
        if shorted[s]:
            continue  # a shorted bypass diode removes the whole substring
        vs = np.zeros_like(I)
        for il in IL[s]:
            key = round(float(il), 6)
            if key not in cache:
                cache[key] = _cell_v(I, key, voc_cell=voc_cell, **cell)
            vs += cache[key]
        V += np.maximum(vs, -0.45)            # bypass diode clamps at about -0.45 V
    V -= I * r_add + I * 0.02                 # added + wiring resistance

    ok = V >= 0
    V, I = V[ok], I[ok]
    if V.size < 5:
        V, I = np.array([0, 0.1]), np.array([0.0, 0.0])
    # turn the (I -> V) table into evenly spaced voltage samples, like a sweep
    order = np.argsort(V)
    V, I = V[order], I[order]
    v_s = np.linspace(max(V.min(), 0.0), V.max(), n_points)
    i_s = np.interp(v_s, V, I)

    # scale to the real panel
    vscale = p["voc"] / (cps * nsub * 0.60)
    v_s, i_s = v_s * vscale, i_s * p["isc"]
    if noise:
        v_s = v_s + rng.normal(0, 0.002 * p["voc"], v_s.size)
        i_s = i_s + rng.normal(0, 0.004 * p["isc"], i_s.size)
    i_s = np.clip(i_s, 0, None)
    return dict(v=v_s.tolist(), i=i_s.tolist(), G=float(G), temp=float(temp_c))


if __name__ == "__main__":
    for f in FAULTS:
        c = simulate(f, 0.6, noise=False, rng=np.random.default_rng(1))
        v, i = np.array(c["v"]), np.array(c["i"])
        print(f"{f:20s} Voc={v.max():5.2f} V  Isc={i[0]:4.2f} A  Pmax={np.max(v*i):5.2f} W")
