import time
import sqlite3
import logging
from datetime import datetime, timezone

from app.ingest import fetch_telemetry

# ================= CONFIG =================
DB_PATH = "ercot_prices.db"
POLL_SECONDS = 60
ROLLING_MINUTES = 15
ALERT_COOLDOWN_MIN = 30

# Thresholds (your specs)
RESERVE_CRITICAL = 2300  # MW
PRICE_WARN = 1000
PRICE_CRITICAL = 1200
LOAD_JUN_SEP = 78000
LOAD_JUL_AUG = 82000
SLOPE_CRITICAL = 100  # MW/min
# =========================================

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)


def is_4cp_window(ts: datetime):
    return (
        ts.weekday() < 5
        and 15 <= ts.hour <= 18
        and ts.month in (6, 7, 8, 9)
    )


def load_threshold_for_month(month):
    return LOAD_JUL_AUG if month in (7, 8) else LOAD_JUN_SEP


def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS telemetry (
            ts_utc TEXT PRIMARY KEY,
            load_mw REAL,
            reserves_mw REAL,
            hub_price REAL,
            load_source TEXT,
            reserves_source TEXT,
            price_source TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS alerts (
            ts_utc TEXT,
            level TEXT,
            reason TEXT
        )
    """)
    conn.commit()
    return conn


def insert_telemetry(conn, t):
    conn.execute("""
        INSERT OR IGNORE INTO telemetry
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (
        t.ts_utc,
        t.load_mw,
        t.reserves_mw,
        t.hub_price,
        t.load_source,
        t.reserves_source,
        t.price_source,
    ))
    conn.commit()


def recent_rows(conn):
    return conn.execute("""
        SELECT ts_utc, load_mw
        FROM telemetry
        WHERE load_mw IS NOT NULL
        ORDER BY ts_utc DESC
        LIMIT ?
    """, (ROLLING_MINUTES,)).fetchall()[::-1]


def compute_slope(rows):
    if len(rows) < 2:
        return None
    t0 = datetime.fromisoformat(rows[0][0])
    t1 = datetime.fromisoformat(rows[-1][0])
    dt_min = (t1 - t0).total_seconds() / 60
    if dt_min <= 0:
        return None
    return (rows[-1][1] - rows[0][1]) / dt_min


def recently_alerted(conn):
    row = conn.execute("""
        SELECT ts_utc FROM alerts
        ORDER BY ts_utc DESC LIMIT 1
    """).fetchone()
    if not row:
        return False
    last = datetime.fromisoformat(row[0])
    return (datetime.now(timezone.utc) - last).total_seconds() < ALERT_COOLDOWN_MIN * 60


def record_alert(conn, level, reason):
    conn.execute(
        "INSERT INTO alerts VALUES (?, ?, ?)",
        (datetime.now(timezone.utc).isoformat(), level, reason)
    )
    conn.commit()


def main():
    log.info(
        "[BOOT] GridWatch 4CP running. Poll=%ss rolling=%smin db=%s",
        POLL_SECONDS, ROLLING_MINUTES, DB_PATH
    )

    conn = init_db()

    while True:
        telemetry = fetch_telemetry()
        insert_telemetry(conn, telemetry)

        rows = recent_rows(conn)
        slope = compute_slope(rows)
        now = datetime.fromisoformat(telemetry.ts_utc)

        if not is_4cp_window(now):
            log.info(
                "[GREEN] ts=%s load=%s MW slope=%s MW/min reserves=%s price=%s reason=off-window",
                telemetry.ts_utc,
                telemetry.load_mw,
                slope,
                telemetry.reserves_mw,
                telemetry.hub_price,
            )
            time.sleep(POLL_SECONDS)
            continue

        level = "GREEN"
        reasons = []

        if slope is not None and slope >= SLOPE_CRITICAL:
            reasons.append(f"rapid load rise {slope:.1f} MW/min")

        if telemetry.reserves_mw is not None and telemetry.reserves_mw < RESERVE_CRITICAL:
            reasons.append(f"low reserves {telemetry.reserves_mw} MW")

        if telemetry.hub_price is not None:
            if telemetry.hub_price >= PRICE_CRITICAL:
                reasons.append(f"price ${telemetry.hub_price}")
            elif telemetry.hub_price >= PRICE_WARN:
                reasons.append(f"elevated price ${telemetry.hub_price}")

        if telemetry.load_mw is not None:
            threshold = load_threshold_for_month(now.month)
            if telemetry.load_mw >= threshold:
                reasons.append(f"high load {telemetry.load_mw} MW")

        if reasons:
            level = "RED" if len(reasons) >= 2 else "YELLOW"

        if level != "GREEN" and not recently_alerted(conn):
            log.warning("[%s ALERT] %s | %s", level, telemetry.ts_utc, "; ".join(reasons))
            record_alert(conn, level, "; ".join(reasons))
        else:
            log.info(
                "[%s] ts=%s load=%s MW slope=%s MW/min reserves=%s price=%s",
                level,
                telemetry.ts_utc,
                telemetry.load_mw,
                slope,
                telemetry.reserves_mw,
                telemetry.hub_price,
            )

        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
