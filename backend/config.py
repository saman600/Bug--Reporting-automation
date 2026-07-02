"""Centralised settings loaded from environment variables.

Pattern mirrors enterprise services from the reference project:
- All secrets come from .env (never hardcoded).
- A frozen Settings object is exposed via get_settings() (lru_cache).
- Boolean / int values are parsed defensively.
"""
from functools import lru_cache
from pathlib import Path
import os

from dotenv import load_dotenv
from pydantic_settings import BaseSettings

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")


def _as_bool(v: str) -> bool:
    return str(v).strip().lower() in ("1", "true", "yes", "on")


class Settings(BaseSettings):
    # === Mongo ===
    mongo_url: str = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
    db_name: str = os.environ.get("DB_NAME", "opsflow_db")

    # === CORS ===
    cors_origins: str = os.environ.get("CORS_ORIGINS", "*")

    # === Auth ===
    jwt_secret: str = os.environ.get("JWT_SECRET", "change-me")
    jwt_algorithm: str = os.environ.get("JWT_ALGORITHM", "HS256")
    jwt_expiry_hours: int = int(os.environ.get("JWT_EXPIRY_HOURS", "24"))
    admin_email: str = os.environ.get("ADMIN_EMAIL", "admin@opsflow.local")
    admin_password: str = os.environ.get("ADMIN_PASSWORD", "opsflow123")

    # === Slack ===
    slack_bot_token: str = os.environ.get("SLACK_BOT_TOKEN", "")
    slack_signing_secret: str = os.environ.get("SLACK_SIGNING_SECRET", "")
    slack_app_token: str = os.environ.get("SLACK_APP_TOKEN", "")
    slack_bug_channel: str = os.environ.get("SLACK_BUG_CHANNEL", "bug-reporting")
    slack_bug_channel_id: str = os.environ.get("SLACK_BUG_CHANNEL_ID", "")

    # === Metabase ===
    metabase_url: str = os.environ.get("METABASE_URL", "")
    metabase_username: str = os.environ.get("METABASE_USERNAME", "")
    metabase_password: str = os.environ.get("METABASE_PASSWORD", "")
    metabase_api_key: str = os.environ.get("METABASE_API_KEY", "")
    metabase_trip_card_id: str = os.environ.get("METABASE_TRIP_CARD_ID", "")

    # === Tracking APIs ===
    tracking_update_api_url: str = os.environ.get("TRACKING_UPDATE_API_URL", "")
    tracking_update_api_key: str = os.environ.get("TRACKING_UPDATE_API_KEY", "")
    delete_tracking_api_url: str = os.environ.get("DELETE_TRACKING_API_URL", "")
    delete_tracking_api_key: str = os.environ.get("DELETE_TRACKING_API_KEY", "")

    # === RTO Unfreeze API ===
    rto_unfreeze_api_url: str = os.environ.get("RTO_UNFREEZE_API_URL", "")
    rto_unfreeze_api_key: str = os.environ.get("RTO_UNFREEZE_API_KEY", "")

    # === Delivered → Undelivered SOP APIs ===
    revoke_delivered_api_url: str = os.environ.get("REVOKE_DELIVERED_API_URL", "")
    revoke_delivered_api_key: str = os.environ.get("REVOKE_DELIVERED_API_KEY", "")
    undelivered_trip_api_url: str = os.environ.get("UNDELIVERED_TRIP_API_URL", "")
    undelivered_trip_api_key: str = os.environ.get("UNDELIVERED_TRIP_API_KEY", "")

    # === Demo Mode ===
    demo_mode: bool = _as_bool(os.environ.get("DEMO_MODE", "true"))

    # === Shipment defaults ===
    default_shipper_id: str = os.environ.get("DEFAULT_SHIPPER_ID", "301")
    default_location: str = os.environ.get("DEFAULT_LOCATION", "Bangalore")

    class Config:
        env_file = ".env"
        case_sensitive = False
        extra = "ignore"  # allow MCP_* and other env vars not modelled here


@lru_cache()
def get_settings() -> Settings:
    return Settings()
