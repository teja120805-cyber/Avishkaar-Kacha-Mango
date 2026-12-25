// SolarFleet React panel for the on-site Pi string monitor.
// Drop into your frontend (e.g. src/components/EdgeStringsPanel.jsx) and render <EdgeStringsPanel />
// on the dashboard or site-detail page. It polls GET /api/edge/state every 2 s.
// If your API runs on another origin, pass apiBase="http://localhost:8000".
// No extra packages; inline styles so it works with any CSS setup.
import { useEffect, useState } from "react";

const C = { ok: "#2ea043", warn: "#d29922", bad: "#f85149", mute: "#8b98a5", line: "#d0d7de" };
const t = (ts) => (ts ? new Date(ts * 1000).toLocaleTimeString() : "-");

export default function EdgeStringsPanel({ apiBase = "" }) {
  const [d, setD] = useState(null);
  const [err, setErr] = useState(null);

  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const r = await fetch(`${apiBase}/api/edge/state`);
        const j = await r.json();
        if (alive) { setD(j); setErr(null); }
      } catch (e) { if (alive) setErr(String(e)); }
    };
    load();
    const id = setInterval(load, 2000);
    return () => { alive = false; clearInterval(id); };
  }, [apiBase]);

  if (err) return <div style={box}>Edge data not reachable: {err}</div>;
  if (!d) return <div style={box}>Loading edge data…</div>;

  const edge = d.edges[0];
  const silentFor = edge ? d.now - edge.last_seen : null;
  const edgeOnline = silentFor !== null && silentFor < 15;
  const openAlerts = d.alerts.filter((a) => a.status === "open");

  return (
    <div style={box}>
      <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", marginBottom: 12 }}>
        <h3 style={{ margin: 0, fontSize: 16 }}>On-site string monitor</h3>
        <Pill color={edgeOnline ? C.ok : C.bad}>
          {edge ? (edgeOnline ? `${edge.edge_id} online` : `${edge.edge_id} silent for ${Math.round(silentFor)} s`) : "no edge device yet"}
        </Pill>
        {d.readings_backfilled > 0 && (
          <Pill color={C.warn}>{d.readings_backfilled} readings arrived late from an offline period</Pill>
        )}
      </div>

      {openAlerts.map((a) => (
        <div key={a.id} style={{ ...banner, borderColor: a.severity === "critical" ? C.bad : C.warn }}>
          <b>{a.inverter_id}{a.string ? ` · String ${a.string}` : ""}</b> · {a.message}
          <div style={{ color: C.mute, fontSize: 12 }}>
            Found on site at {t(a.ts)} · reached SolarFleet at {t(a.received_at)}
            {a.received_at - a.ts > 10 ? " (detected while offline)" : ""}
          </div>
        </div>
      ))}

      {d.inverters.map((r) => (
        <div key={r.inverter_id} style={{ marginBottom: 14 }}>
          <div style={{ color: C.mute, fontSize: 13, marginBottom: 6 }}>
            {r.inverter_id} · sun {r.irradiance ?? "-"} W/m² · updated {t(r.ts)}
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            {r.strings.map((s) => {
              const col = s.state === "open" ? C.bad : s.state === "weak" ? C.warn : C.ok;
              const h = (Math.max(0, Math.min(1.2, s.ratio)) / 1.2) * 100;
              return (
                <div key={s.n} style={{ flex: 1, textAlign: "center", border: `1px solid ${s.state === "ok" ? C.line : col}`, borderRadius: 8, padding: 6 }}>
                  <b>S{s.n}</b>
                  <div style={{ height: 80, background: "#f0f2f4", borderRadius: 4, position: "relative", margin: "6px 0", overflow: "hidden" }}>
                    <div style={{ position: "absolute", bottom: 0, left: 0, right: 0, height: `${h}%`, background: col, transition: "height .5s" }} />
                  </div>
                  <div style={{ fontWeight: 700 }}>{Math.round(s.ratio * 100)}%</div>
                  <div style={{ fontSize: 11, color: C.mute }}>{s.i.toFixed(2)} A</div>
                </div>
              );
            })}
          </div>
        </div>
      ))}

      <details>
        <summary style={{ cursor: "pointer", color: C.mute, fontSize: 13 }}>Alert history ({d.alerts.length})</summary>
        {d.alerts.map((a) => (
          <div key={a.id} style={{ fontSize: 13, padding: "4px 0", opacity: a.status === "cleared" ? 0.6 : 1 }}>
            {t(a.ts)} · {a.inverter_id}{a.string ? ` S${a.string}` : ""} · {a.type} · {a.status}
            {a.cleared_ts ? ` at ${t(a.cleared_ts)}` : ""}
          </div>
        ))}
      </details>
    </div>
  );
}

function Pill({ color, children }) {
  return <span style={{ fontSize: 12, padding: "3px 9px", borderRadius: 999, background: `${color}22`, color }}>{children}</span>;
}

const box = { border: "1px solid #d0d7de", borderRadius: 10, padding: 16, fontFamily: "inherit" };
const banner = { borderLeft: "4px solid", padding: "8px 10px", marginBottom: 10, background: "#fff8f0", borderRadius: 4 };
