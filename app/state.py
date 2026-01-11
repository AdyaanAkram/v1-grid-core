from __future__ import annotations
from dataclasses import dataclass
from enum import Enum
from typing import Optional, Dict, Any
from datetime import datetime, timezone


class AlertState(str, Enum):
    IDLE = "IDLE"
    WATCH = "WATCH"
    ACTION = "ACTION"
    CLEAR = "CLEAR"


@dataclass
class Decision:
    state: AlertState
    reason: str
    level: str  # NONE | YELLOW | RED | CLEAR
    payload: Dict[str, Any]


@dataclass
class Memory:
    state: AlertState = AlertState.IDLE
    last_yellow_ts: Optional[datetime] = None
    last_red_ts: Optional[datetime] = None
    last_clear_ts: Optional[datetime] = None
    session_peak_load_mw: float = 0.0


def seasonal_thresholds(ts_utc: datetime) -> Dict[str, float]:
    """
    ERCOT seasonal 4CP thresholds.
    """
    month = ts_utc.month

    if month in (7, 8):          # July / August
        action = 82_000
    elif month in (6, 9):        # June / September
        action = 78_000
    else:
        # Non-4CP months: still run logic, but softer
        action = 72_000

    watch = action * 0.97
    return {"watch": watch, "action": action}


def decide(
    mem: Memory,
    ts_utc: datetime,
    load_mw: Optional[float],
    reserves_mw: Optional[float],
    price: Optional[float],
    slope_mw_per_min: Optional[float],
    cfg: Dict[str, Any],
) -> Decision:

    # Update session peak
    if load_mw is not None:
        mem.session_peak_load_mw = max(mem.session_peak_load_mw, load_mw)

    thresholds = seasonal_thresholds(ts_utc)
    load_watch = thresholds["watch"]
    load_action = thresholds["action"]

    reserve_critical = cfg["reserve_critical_mw"]
    price_yellow = cfg["price_yellow"]
    price_red = cfg["price_red"]
    slope_action = cfg["slope_action_mw_per_min"]

    sig_watch = load_mw is not None and load_mw >= load_watch
    sig_action = load_mw is not None and load_mw >= load_action
    sig_reserve = reserves_mw is not None and reserves_mw <= reserve_critical
    sig_price_y = price is not None and price >= price_yellow
    sig_price_r = price is not None and price >= price_red
    sig_slope = slope_mw_per_min is not None and slope_mw_per_min >= slope_action

    # --- STATE TRANSITIONS ---

    if mem.state == AlertState.IDLE:
        if sig_watch or sig_price_y or sig_reserve:
            mem.state = AlertState.WATCH
            mem.last_yellow_ts = ts_utc
            return Decision(
                mem.state,
                "Entering WATCH (pre-4CP conditions)",
                "YELLOW",
                payload(mem, ts_utc, load_mw, reserves_mw, price, slope_mw_per_min, thresholds),
            )
        return Decision(mem.state, "Stable", "NONE", payload(mem, ts_utc, load_mw, reserves_mw, price, slope_mw_per_min, thresholds))

    if mem.state == AlertState.WATCH:
        if sig_action or sig_price_r or sig_reserve or (sig_watch and sig_slope):
            mem.state = AlertState.ACTION
            mem.last_red_ts = ts_utc
            return Decision(
                mem.state,
                "4CP EVENT LIKELY – ACTION REQUIRED",
                "RED",
                payload(mem, ts_utc, load_mw, reserves_mw, price, slope_mw_per_min, thresholds),
            )
        return Decision(mem.state, "Holding WATCH", "NONE", payload(mem, ts_utc, load_mw, reserves_mw, price, slope_mw_per_min, thresholds))

    if mem.state == AlertState.ACTION:
        drop_ok = load_mw is not None and load_mw <= mem.session_peak_load_mw * 0.97
        slope_ok = slope_mw_per_min is not None and slope_mw_per_min <= 0

        if drop_ok or slope_ok:
            mem.state = AlertState.CLEAR
            mem.last_clear_ts = ts_utc
            return Decision(
                mem.state,
                "Peak passed – all clear",
                "CLEAR",
                payload(mem, ts_utc, load_mw, reserves_mw, price, slope_mw_per_min, thresholds),
            )
        return Decision(mem.state, "Holding ACTION", "NONE", payload(mem, ts_utc, load_mw, reserves_mw, price, slope_mw_per_min, thresholds))

    if mem.state == AlertState.CLEAR:
        cooldown = cfg["clear_cooldown_min"] * 60
        if mem.last_clear_ts and (ts_utc - mem.last_clear_ts).total_seconds() > cooldown:
            mem.state = AlertState.IDLE
            mem.session_peak_load_mw = 0.0
            return Decision(mem.state, "Reset to IDLE", "NONE", payload(mem, ts_utc, load_mw, reserves_mw, price, slope_mw_per_min, thresholds))
        return Decision(mem.state, "Cooling down", "NONE", payload(mem, ts_utc, load_mw, reserves_mw, price, slope_mw_per_min, thresholds))

    return Decision(mem.state, "No-op", "NONE", {})


def payload(mem, ts, load, reserves, price, slope, thresholds):
    return {
        "ts_utc": ts.isoformat(),
        "state": mem.state.value,
        "load_mw": load,
        "reserves_mw": reserves,
        "price": price,
        "slope_mw_per_min": slope,
        "session_peak_load_mw": mem.session_peak_load_mw,
        "watch_threshold": thresholds["watch"],
        "action_threshold": thresholds["action"],
    }
