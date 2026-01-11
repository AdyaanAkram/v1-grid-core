# app/ingest.py
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional, Tuple

import pandas as pd
from gridstatus import Ercot, Markets

log = logging.getLogger(__name__)

# Constants / identifiers
HUB_NAME = "HB_HUBAVG"


@dataclass
class Telemetry:
    ts_utc: str
    load_mw: Optional[float]
    reserves_mw: Optional[float]
    hub_price: Optional[float]
    load_source: str
    reserves_source: str
    price_source: str


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def fetch_telemetry() -> Telemetry:
    """
    Pull latest:
      - System load (MW)
      - PRC / reserves (MW)
      - Real-time 15-min SPP hub price (HB_HUBAVG)

    Uses gridstatus which handles ERCOT endpoints + parsing.
    """
    ercot = Ercot()

    ts_utc = _utc_now_iso()

    load_mw: Optional[float] = None
    reserves_mw: Optional[float] = None
    hub_price: Optional[float] = None

    load_source = "ercot:get_load(latest)"
    reserves_source = "ercot:get_status(latest)"
    price_source = f"ercot:get_spp(latest,RTM15,{HUB_NAME})"

    # --- Load ---
    try:
        df_load = ercot.get_load("latest")  # returns a DF
        # gridstatus typically uses columns: Time, Load (or Load Forecast etc depending)
        # We'll grab the last row and pick the column that looks like actual load.
        # Common patterns: "Load", "System Load"
        if df_load is not None and len(df_load) > 0:
            row = df_load.iloc[-1]
            # try common column names
            for col in ["Load", "System Load", "Actual Load", "ERCOT"]:
                if col in df_load.columns:
                    load_mw = float(row[col])
                    load_source = f"ercot:get_load(latest).{col}"
                    break
            # fallback: pick first numeric column that isn't time-like
            if load_mw is None:
                numeric_cols = [c for c in df_load.columns if pd.api.types.is_numeric_dtype(df_load[c])]
                if numeric_cols:
                    load_mw = float(row[numeric_cols[0]])
                    load_source = f"ercot:get_load(latest).{numeric_cols[0]}"
    except Exception as e:
        log.warning("[INGEST] Load unavailable: %s", e)
        load_source = f"error:{type(e).__name__}"

    # --- Reserves / PRC ---
    try:
        status = ercot.get_status("latest")
        # GridStatus(reserves=...) is a float
        reserves_mw = float(status.reserves) if status and status.reserves is not None else None
    except Exception as e:
        log.warning("[INGEST] Reserves unavailable: %s", e)
        reserves_source = f"error:{type(e).__name__}"

    # --- Hub Price (RTM 15-min SPP) ---
    try:
        df_spp = ercot.get_spp(
            date="latest",
            market=Markets.REAL_TIME_15_MIN,
            locations=[HUB_NAME],
            location_type="hub",
        )
        if df_spp is not None and len(df_spp) > 0:
            # columns are typically: Time, Market, Location, SPP
            hub_price = float(df_spp.iloc[-1]["SPP"])
    except Exception as e:
        log.warning("[INGEST] Price unavailable: %s", e)
        price_source = f"error:{type(e).__name__}"

    t = Telemetry(
        ts_utc=ts_utc,
        load_mw=load_mw,
        reserves_mw=reserves_mw,
        hub_price=hub_price,
        load_source=load_source,
        reserves_source=reserves_source,
        price_source=price_source,
    )

    log.info(
        "[INGEST] ts=%s load=%s reserves=%s price=%s",
        t.ts_utc, t.load_mw, t.reserves_mw, t.hub_price
    )
    return t
