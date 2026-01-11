from typing import List
from app.config import settings
from app.engine import Alert

def _send_twilio(message: str) -> None:
    from twilio.rest import Client

    client = Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)
    tos = [x.strip() for x in settings.TWILIO_TO.split(",") if x.strip()]
    for to in tos:
        client.messages.create(
            body=message,
            from_=settings.TWILIO_FROM,
            to=to,
        )

def dispatch_alerts(alerts: List[Alert]) -> None:
    for a in alerts:
        # Always print
        print(f"[{a.severity}] {a.alert_type} | {a.ts_utc.isoformat()} | {a.message}")

        # Optional Twilio
        if settings.TWILIO_ENABLED:
            _send_twilio(a.message)
