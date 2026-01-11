import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()

@dataclass(frozen=True)
class Settings:
    # Loop
    POLL_SECONDS: int = int(os.getenv("POLL_SECONDS", "60"))
    ROLLING_MINUTES: int = int(os.getenv("ROLLING_MINUTES", "15"))

    # SQLite
    SQLITE_PATH: str = os.getenv("SQLITE_PATH", "ercot_prices.db")

    # ERCOT identifiers
    # Price CSV: you already proved this works (10008 gives you HB_HUBAVG RTM)
    RTM_REPORT_TYPE_ID: str = os.getenv("RTM_REPORT_TYPE_ID", "10008")

    # Thresholds (your values)
    RESERVES_CRITICAL_MW: float = float(os.getenv("RESERVES_CRITICAL_MW", "2300"))

    PRICE_LIGHT_WARNING: float = float(os.getenv("PRICE_LIGHT_WARNING", "1000"))
    PRICE_WARNING: float = float(os.getenv("PRICE_WARNING", "1200"))

    # Rising load slope thresholds (MW/min)
    SLOPE_CRITICAL: float = float(os.getenv("SLOPE_CRITICAL", "100"))

    # 4CP settings
    FOUR_CP_START_HOUR_LOCAL: int = int(os.getenv("FOUR_CP_START_HOUR_LOCAL", "15"))  # 3pm
    FOUR_CP_END_HOUR_LOCAL: int = int(os.getenv("FOUR_CP_END_HOUR_LOCAL", "18"))      # 6pm

    # June/Sep max load threshold
    MAX_LOAD_JUN_SEP: float = float(os.getenv("MAX_LOAD_JUN_SEP", "78000"))
    # Jul/Aug max load threshold
    MAX_LOAD_JUL_AUG: float = float(os.getenv("MAX_LOAD_JUL_AUG", "82000"))

    # Twilio (optional)
    TWILIO_ENABLED: bool = os.getenv("TWILIO_ENABLED", "false").lower() == "true"
    TWILIO_ACCOUNT_SID: str = os.getenv("TWILIO_ACCOUNT_SID", "")
    TWILIO_AUTH_TOKEN: str = os.getenv("TWILIO_AUTH_TOKEN", "")
    TWILIO_FROM: str = os.getenv("TWILIO_FROM", "")
    TWILIO_TO: str = os.getenv("TWILIO_TO", "")  # comma-separated supported

    # OpenAI (optional; system works without it)
    OPENAI_ENABLED: bool = os.getenv("OPENAI_ENABLED", "false").lower() == "true"
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
    OPENAI_MODEL: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

settings = Settings()
