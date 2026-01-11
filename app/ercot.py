import csv
import io
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional, Tuple, Dict, Any, List

import requests
from bs4 import BeautifulSoup

from app.config import settings

MIS_LIST_URL = "https://www.ercot.com/misapp/servlets/IceDocListJsonWS"
MIS_DOWNLOAD_URL = "https://www.ercot.com/misdownload/servlets/mirDownload"
REALTIME_CONDITIONS_URL = "https://www.ercot.com/content/cdr/html/real_time_system_conditions.html"

UA_HEADERS = {
    "User-Agent": "GridWatch4CP/1.0 (+https://example.com)",
    "Accept": "*/*",
}

@dataclass
class RTMPrice:
    ts_utc: datetime
    hub_price: float
    hub_name: str

@dataclass
class RealtimeConditions:
    ts_utc: datetime
    load_mw: Optional[float]
    reserves_mw: Optional[float]
    raw: Dict[str, str]

def _now_ms_suffix() -> str:
    return str(int(time.time()))

def _get_json(url: str, params: Dict[str, Any]) -> Dict[str, Any]:
    r = requests.get(url, params=params, headers=UA_HEADERS, timeout=20)
    r.raise_for_status()
    return r.json()

def _download_bytes(doclookup_id: str) -> bytes:
    r = requests.get(MIS_DOWNLOAD_URL, params={"doclookupId": doclookup_id}, headers=UA_HEADERS, timeout=30)
    r.raise_for_status()
    return r.content

def fetch_latest_rtm_hubavg_price() -> Optional[RTMPrice]:
    """
    Pull latest RTM CSV from MIS (reportTypeId=10008 by default),
    parse HB_HUBAVG.
    """
    params = {"reportTypeId": settings.RTM_REPORT_TYPE_ID, f"_{_now_ms_suffix()}": _now_ms_suffix()}
    payload = _get_json(MIS_LIST_URL, params=params)

    # Defensive parsing: ERCOT's JSON shape can vary
    docs = payload.get("ListDocsByRptTypeRes", {}).get("DocList", [])
    if not docs:
        return None

    # Pick most recent posted doc (largest doclookupId is often newest, but use "PublishDate" if present)
    def sort_key(d: Dict[str, Any]):
        return (
            d.get("PublishDate", ""),
            d.get("Created", ""),
            int(d.get("DocLookupId", 0) or 0),
        )

    docs_sorted = sorted(docs, key=sort_key, reverse=True)

    # Try a few recent docs until we find HB_HUBAVG + a timestamp
    for d in docs_sorted[:8]:
        doc_id = str(d.get("DocLookupId") or d.get("docLookupId") or "")
        if not doc_id:
            continue

        content = _download_bytes(doc_id)

        # Many MIS downloads are zipped; BUT your current pipeline is reading them directly as CSV.
        # If ERCOT returns ZIP in the future, you'd add unzip here.
        # We'll attempt CSV decode; if it fails, skip.
        try:
            text = content.decode("utf-8", errors="ignore")
        except Exception:
            continue

        # Parse CSV
        reader = csv.DictReader(io.StringIO(text))
        rows = list(reader)
        if not rows:
            continue

        # Find candidate columns
        # Common patterns: "SettlementPoint", "SettlementPointPrice", "Timestamp" or "DeliveryDate/DeliveryHour"
        # We'll look for HB_HUBAVG row and best-effort timestamp.
        for row in rows:
            sp = (row.get("SettlementPoint") or row.get("Settlement Point") or row.get("SettlementPointName") or "").strip()
            if sp != "HB_HUBAVG":
                continue

            # price field
            price_str = (
                row.get("SettlementPointPrice")
                or row.get("Settlement Point Price")
                or row.get("SPP")
                or row.get("Price")
                or ""
            )
            try:
                price = float(price_str)
            except Exception:
                continue

            # timestamp field
            ts_str = (row.get("Timestamp") or row.get("timestamp") or "").strip()

            # Some files use "DeliveryDate" + "DeliveryHour" or "IntervalEnding"
            if not ts_str:
                dd = (row.get("DeliveryDate") or row.get("Delivery Date") or "").strip()
                he = (row.get("HourEnding") or row.get("Hour Ending") or "").strip()
                ie = (row.get("IntervalEnding") or row.get("Interval Ending") or "").strip()
                # best-effort build
                ts_str = " ".join(x for x in [dd, ie or he] if x)

            ts_utc = _parse_any_timestamp_to_utc(ts_str)
            if not ts_utc:
                # as fallback, use "PublishDate" from doc list if parseable
                ts_utc = _parse_any_timestamp_to_utc(str(d.get("PublishDate", ""))) or datetime.now(timezone.utc)

            return RTMPrice(ts_utc=ts_utc, hub_price=price, hub_name="HB_HUBAVG")

    return None

def fetch_realtime_conditions() -> Optional[RealtimeConditions]:
    """
    Scrape ERCOT 'real_time_system_conditions.html' for:
    - Actual System Demand (MW)
    - Current Operating Reserves (MW) (label varies)
    """
    r = requests.get(REALTIME_CONDITIONS_URL, headers=UA_HEADERS, timeout=20)
    r.raise_for_status()

    soup = BeautifulSoup(r.text, "lxml")

    # The page includes "Last Updated:" text
    page_text = soup.get_text(" ", strip=True)
    ts_utc = _extract_last_updated_utc(page_text) or datetime.now(timezone.utc)

    # Extract key/value pairs from table rows
    raw: Dict[str, str] = {}
    for tr in soup.find_all("tr"):
        tds = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
        if len(tds) < 2:
            continue
        k = tds[0].strip()
        v = tds[1].strip()
        if k and v:
            raw[k] = v

    load_mw = _pick_number_from_labels(raw, [
        "Actual System Demand",
        "Actual System Load",
        "Actual Demand",
    ])

    reserves_mw = _pick_number_from_labels(raw, [
        "Current Operating Reserve",
        "Current Operating Reserves",
        "Operating Reserve",
        "Operating Reserves",
        "Current Operating Reserve (MW)",
    ])

    return RealtimeConditions(ts_utc=ts_utc, load_mw=load_mw, reserves_mw=reserves_mw, raw=raw)

def _pick_number_from_labels(raw: Dict[str, str], labels: List[str]) -> Optional[float]:
    for lbl in labels:
        if lbl in raw:
            return _parse_number(raw[lbl])
    # fuzzy contains match
    for k, v in raw.items():
        for lbl in labels:
            if lbl.lower() in k.lower():
                num = _parse_number(v)
                if num is not None:
                    return num
    return None

def _parse_number(s: str) -> Optional[float]:
    # "78,123 MW" -> 78123
    s = s.replace(",", "").replace("MW", "").strip()
    try:
        return float(s)
    except Exception:
        return None

def _extract_last_updated_utc(text: str) -> Optional[datetime]:
    # The site uses US/Central text; we’ll parse and assume Central then convert to UTC.
    # If parsing fails, return None.
    import re
    from zoneinfo import ZoneInfo

    m = re.search(r"Last Updated:\s*([A-Za-z]{3,9}\s+\d{1,2},\s+\d{4}\s+\d{1,2}:\d{2}\s*(AM|PM)?)", text)
    if not m:
        return None
    ts_str = m.group(1)

    for fmt in ("%B %d, %Y %I:%M %p", "%B %d, %Y %H:%M"):
        try:
            local = datetime.strptime(ts_str, fmt).replace(tzinfo=ZoneInfo("America/Chicago"))
            return local.astimezone(timezone.utc)
        except Exception:
            continue
    return None

def _parse_any_timestamp_to_utc(ts_str: str) -> Optional[datetime]:
    if not ts_str:
        return None
    ts_str = ts_str.strip()

    from zoneinfo import ZoneInfo
    # Try ISO first
    try:
        dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        pass

    # Try a few common formats
    fmts = [
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%m/%d/%Y %H:%M:%S",
        "%m/%d/%Y %H:%M",
        "%m/%d/%Y %I:%M:%S %p",
        "%m/%d/%Y %I:%M %p",
        "%Y-%m-%dT%H:%M:%S",
    ]
    for fmt in fmts:
        try:
            dt = datetime.strptime(ts_str, fmt).replace(tzinfo=ZoneInfo("America/Chicago"))
            return dt.astimezone(timezone.utc)
        except Exception:
            continue

    return None
