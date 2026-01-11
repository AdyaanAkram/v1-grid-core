# GridWatch 4CP (v1)

## What it does
Every 60 seconds:
- pulls RTM hub price (HB_HUBAVG) from ERCOT MIS
- pulls realtime conditions (load + reserves) from ERCOT realtime conditions page
- stores everything in SQLite
- keeps a rolling ~15-minute in-memory window
- calculates load slope (MW/min)
- fires alerts based on thresholds (price, reserves, 4CP risk)

## Setup
```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
