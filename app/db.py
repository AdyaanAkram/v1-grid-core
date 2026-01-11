import sqlite3
from contextlib import contextmanager
from typing import Optional, Dict, Any, List, Tuple
from app.config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS telemetry (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts_utc TEXT NOT NULL,
  load_mw REAL,
  reserves_mw REAL,
  hub_price REAL,
  source TEXT
);

CREATE INDEX IF NOT EXISTS idx_telemetry_ts ON telemetry(ts_utc);

CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts_utc TEXT NOT NULL,
  alert_type TEXT NOT NULL,
  severity TEXT NOT NULL,
  message TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_alerts_ts ON alerts(ts_utc);
"""

@contextmanager
def connect():
    c = sqlite3.connect(settings.SQLITE_PATH)
    try:
        yield c
    finally:
        c.commit()
        c.close()

def init_db() -> None:
    with connect() as c:
        c.executescript(SCHEMA)

def insert_telemetry(ts_utc: str, load_mw: Optional[float], reserves_mw: Optional[float],
                     hub_price: Optional[float], source: str) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO telemetry(ts_utc, load_mw, reserves_mw, hub_price, source) VALUES (?,?,?,?,?)",
            (ts_utc, load_mw, reserves_mw, hub_price, source),
        )

def insert_alert(ts_utc: str, alert_type: str, severity: str, message: str) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO alerts(ts_utc, alert_type, severity, message) VALUES (?,?,?,?)",
            (ts_utc, alert_type, severity, message),
        )

def latest_telemetry(limit: int = 20) -> List[Tuple]:
    with connect() as c:
        return c.execute(
            "SELECT ts_utc, load_mw, reserves_mw, hub_price FROM telemetry ORDER BY ts_utc DESC LIMIT ?",
            (limit,),
        ).fetchall()
