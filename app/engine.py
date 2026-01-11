from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Deque, Optional, List, Tuple

from zoneinfo import ZoneInfo

from app.config import settings
from app.db import insert_alert

@dataclass
class RollingPoint:
    ts_utc: datetime
    load_mw: Optional[float]
    reserves_mw: Optional[float]
    hub_price: Optional[float]

@dataclass
class Alert:
    ts_utc: datetime
    alert_type: str
    severity: str  # INFO | LIGHT | WARNING | CRITICAL
    message: str

class AlertEngine:
    def __init__(self):
        self.window: Deque[RollingPoint] = deque(maxlen=self._max_points())

    def _max_points(self) -> int:
        # 60s polling → 15 minutes ≈ 15 points (+buffer)
        return max(10, settings.ROLLING_MINUTES + 2)

    def add_point(self, p: RollingPoint) -> List[Alert]:
        self.window.append(p)
        alerts: List[Alert] = []

        # compute slope MW/min over window
        slope = self._load_slope_mw_per_min()

        # checks
        alerts += self._check_price(p)
        alerts += self._check_reserves(p)
        alerts += self._check_4cp(p, slope)

        # persist alerts
        for a in alerts:
            insert_alert(a.ts_utc.isoformat(), a.alert_type, a.severity, a.message)

        return alerts

    def _load_slope_mw_per_min(self) -> Optional[float]:
        pts = [x for x in self.window if x.load_mw is not None]
        if len(pts) < 2:
            return None
        oldest = pts[0]
        newest = pts[-1]
        dt_min = (newest.ts_utc - oldest.ts_utc).total_seconds() / 60.0
        if dt_min <= 0:
            return None
        return (newest.load_mw - oldest.load_mw) / dt_min

    def _check_price(self, p: RollingPoint) -> List[Alert]:
        if p.hub_price is None:
            return []
        if p.hub_price >= settings.PRICE_WARNING:
            return [Alert(p.ts_utc, "PRICE", "WARNING", f"🚨 Price warning: HB_HUBAVG RTM = ${p.hub_price:,.2f}")]
        if p.hub_price >= settings.PRICE_LIGHT_WARNING:
            return [Alert(p.ts_utc, "PRICE", "LIGHT", f"⚠️ Price elevated: HB_HUBAVG RTM = ${p.hub_price:,.2f}")]
        return []

    def _check_reserves(self, p: RollingPoint) -> List[Alert]:
        if p.reserves_mw is None:
            return []
        if p.reserves_mw < settings.RESERVES_CRITICAL_MW:
            return [Alert(p.ts_utc, "RESERVES", "CRITICAL",
                          f"🚨 Reserves critical: {p.reserves_mw:,.0f} MW (< {settings.RESERVES_CRITICAL_MW:,.0f} MW)")]
        return []

    def _month_based_max_load(self, ts_local: datetime) -> float:
        # June/September -> 78k; July/Aug -> 82k; other months: use 78k baseline
        m = ts_local.month
        if m in (7, 8):
            return settings.MAX_LOAD_JUL_AUG
        if m in (6, 9):
            return settings.MAX_LOAD_JUN_SEP
        return settings.MAX_LOAD_JUN_SEP

    def _check_4cp(self, p: RollingPoint, slope: Optional[float]) -> List[Alert]:
        if p.load_mw is None:
            return []

        local = p.ts_utc.astimezone(ZoneInfo("America/Chicago"))

        # Only weekdays, only 3–6pm local
        if local.weekday() >= 5:  # Sat/Sun
            return []
        if not (settings.FOUR_CP_START_HOUR_LOCAL <= local.hour < settings.FOUR_CP_END_HOUR_LOCAL):
            return []

        max_load = self._month_based_max_load(local)

        # 4CP “risk” score rules (simple v1):
        # - load above threshold
        # - slope above critical
        triggers: List[str] = []
        if p.load_mw >= max_load:
            triggers.append(f"Load ≥ {max_load:,.0f} MW")
        if slope is not None and slope >= settings.SLOPE_CRITICAL:
            triggers.append(f"Slope {slope:,.0f} MW/min")

        if not triggers:
            return []

        msg = (
            "🚨 4CP RISK: " +
            ", ".join(triggers) +
            f" | Current load={p.load_mw:,.0f} MW" +
            (f", slope={slope:,.0f} MW/min" if slope is not None else "") +
            (f", reserves={p.reserves_mw:,.0f} MW" if p.reserves_mw is not None else "") +
            (f", price=${p.hub_price:,.2f}" if p.hub_price is not None else "")
        )
        return [Alert(p.ts_utc, "4CP", "WARNING", msg)]
