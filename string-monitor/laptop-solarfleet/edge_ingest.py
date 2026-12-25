"""
SolarFleet: receiver for the on-site Pi (edge) string monitor.

Add to your FastAPI backend:

    from edge_ingest import router as edge_router
    app.include_router(edge_router)

Endpoints
    POST /api/edge/ingest   the Pi sends {site_id, edge_id, sent_at, alerts:[...], readings:[...]}
                            with header X-API-Key. Safe to resend: alerts are upserted by id,
                            readings are de-duplicated by uid.
    GET  /api/edge/state    latest strings per inverter, alerts, and how much backlog arrived late.

Storage is a small SQLite file (EDGE_DB, default ./edge_data.db) so this works without touching
your PostgreSQL models. Later you can move it into TimescaleDB: readings -> a hypertable keyed by
(ts, site_id, inverter_id, string), alerts -> your existing alerts table.

Settings (environment): EDGE_API_KEY (default "demo-key"), EDGE_DB.
"""
import json
import os
import sqlite3
import threading
import time
from typing import Any, List, Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

API_KEY = os.environ.get("EDGE_API_KEY", "demo-key")
DB_PATH = os.environ.get("EDGE_DB", "edge_data.db")
LATE_AFTER_S = 10  # a reading that arrives this much after it was measured came from the offline backlog

router = APIRouter(prefix="/api/edge", tags=["edge"])
_lock = threading.Lock()
_db = sqlite3.connect(DB_PATH, check_same_thread=False)
_db.executescript("""
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS edge_readings(
    uid TEXT PRIMARY KEY, site_id TEXT, edge_id TEXT, inverter_id TEXT, ts REAL, received_at REAL,
    late INTEGER, data TEXT);
CREATE INDEX IF NOT EXISTS er_inv_ts ON edge_readings(inverter_id, ts);
CREATE TABLE IF NOT EXISTS edge_alerts(
    id TEXT PRIMARY KEY, site_id TEXT, edge_id TEXT, inverter_id TEXT, string INTEGER, type TEXT,
    severity TEXT, message TEXT, ratio REAL, lost_w REAL, status TEXT, ts REAL, cleared_ts REAL,
    updated_ts REAL, received_at REAL);
CREATE TABLE IF NOT EXISTS edge_devices(
    edge_id TEXT PRIMARY KEY, site_id TEXT, last_seen REAL, last_batch INTEGER, last_late INTEGER);
""")
_db.commit()


class Alert(BaseModel):
    id: str
    ts: float
    inverter_id: str
    string: Optional[int] = None
    type: str
    severity: str
    message: str
    ratio: Optional[float] = None
    lost_w: Optional[float] = None
    status: str
    cleared_ts: Optional[float] = None
    updated_ts: float


class Batch(BaseModel):
    site_id: str
    edge_id: str
    sent_at: float
    alerts: List[Alert] = []
    readings: List[dict] = []


@router.post("/ingest")
def ingest(batch: Batch, x_api_key: str = Header(default="")) -> Any:
    if x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="bad API key")
    now = time.time()
    late = 0
    with _lock:
        for r in batch.readings:
            is_late = int(now - float(r.get("ts", now)) > LATE_AFTER_S)
            cur = _db.execute(
                "INSERT OR IGNORE INTO edge_readings VALUES(?,?,?,?,?,?,?,?)",
                (r.get("uid"), batch.site_id, batch.edge_id, r.get("inverter_id"), r.get("ts"), now, is_late,
                 json.dumps(r)))
            late += is_late * cur.rowcount
        for a in batch.alerts:
            _db.execute("""INSERT INTO edge_alerts VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                           ON CONFLICT(id) DO UPDATE SET type=excluded.type, severity=excluded.severity,
                             message=excluded.message, ratio=excluded.ratio, lost_w=excluded.lost_w,
                             status=excluded.status, cleared_ts=excluded.cleared_ts,
                             updated_ts=excluded.updated_ts, received_at=excluded.received_at
                           WHERE excluded.updated_ts >= edge_alerts.updated_ts""",
                        (a.id, batch.site_id, batch.edge_id, a.inverter_id, a.string, a.type, a.severity,
                         a.message, a.ratio, a.lost_w, a.status, a.ts, a.cleared_ts, a.updated_ts, now))
        _db.execute("""INSERT INTO edge_devices VALUES(?,?,?,?,?) ON CONFLICT(edge_id) DO UPDATE SET
                       site_id=excluded.site_id, last_seen=excluded.last_seen,
                       last_batch=excluded.last_batch, last_late=excluded.last_late""",
                    (batch.edge_id, batch.site_id, now, len(batch.readings), late))
        _db.commit()
    # Hook: this is where you would notify (push / email / WhatsApp) for new critical alerts.
    return {"ok": True, "readings": len(batch.readings), "alerts": len(batch.alerts), "late": late}


@router.get("/state")
def state() -> Any:
    with _lock:
        latest = _db.execute("""SELECT data FROM edge_readings r WHERE ts = (
                                  SELECT MAX(ts) FROM edge_readings WHERE inverter_id = r.inverter_id)""").fetchall()
        alerts = _db.execute("""SELECT id, site_id, edge_id, inverter_id, string, type, severity, message, ratio,
                                       lost_w, status, ts, cleared_ts, updated_ts, received_at
                                FROM edge_alerts ORDER BY updated_ts DESC LIMIT 30""").fetchall()
        devices = _db.execute("SELECT edge_id, site_id, last_seen, last_batch, last_late FROM edge_devices").fetchall()
        late_total = _db.execute("SELECT COUNT(*) FROM edge_readings WHERE late=1").fetchone()[0]
        total = _db.execute("SELECT COUNT(*) FROM edge_readings").fetchone()[0]
    akeys = ["id", "site_id", "edge_id", "inverter_id", "string", "type", "severity", "message", "ratio", "lost_w",
             "status", "ts", "cleared_ts", "updated_ts", "received_at"]
    dkeys = ["edge_id", "site_id", "last_seen", "last_batch", "last_late"]
    return {
        "now": time.time(),
        "inverters": [json.loads(r[0]) for r in latest],
        "alerts": [dict(zip(akeys, a)) for a in alerts],
        "edges": [dict(zip(dkeys, d)) for d in devices],
        "readings_total": total,
        "readings_backfilled": late_total,
    }
