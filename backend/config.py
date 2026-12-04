"""Application configuration loaded from environment variables."""

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent

load_dotenv(BASE_DIR / ".env")


def _build_database_url() -> str:
    """Build SQLAlchemy database URL from environment variables."""
    explicit_url = os.getenv("DATABASE_URL", "").strip()
    if explicit_url:
        return explicit_url

    db_engine = os.getenv("DB_ENGINE", "mysql").strip().lower()
    if db_engine == "sqlite":
        sqlite_path = os.getenv("SQLITE_PATH", str(BASE_DIR / "roboreq_local.sqlite"))
        return f"sqlite:///{sqlite_path}"

    user = os.getenv("MYSQL_USER", "root")
    password = os.getenv("MYSQL_PASSWORD", "")
    host = os.getenv("MYSQL_HOST", "127.0.0.1")
    port = os.getenv("MYSQL_PORT", "3306")
    db_name = os.getenv("MYSQL_DATABASE", "roboreq_db")
    cloud_sql_conn = os.getenv("CLOUD_SQL_CONNECTION_NAME", "").strip()

    if cloud_sql_conn:
        unix_socket = f"/cloudsql/{cloud_sql_conn}"
        return f"mysql+pymysql://{user}:{password}@/{db_name}?unix_socket={unix_socket}&charset=utf8mb4"

    auth = f"{user}:{password}" if password else user
    return f"mysql+pymysql://{auth}@{host}:{port}/{db_name}?charset=utf8mb4"


class Config:
    """Central Flask and service configuration."""

    ENV = os.getenv("FLASK_ENV", "development")
    DEBUG = os.getenv("FLASK_DEBUG", "0") == "1"
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-insecure-secret-change-in-production")
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", SECRET_KEY)
    JWT_EXPIRY_HOURS = int(os.getenv("JWT_EXPIRY_HOURS", "24"))

    DATABASE_URL = _build_database_url()
    SQLALCHEMY_ECHO = os.getenv("SQLALCHEMY_ECHO", "0") == "1"

    # CORS origins (comma-separated, e.g. https://roboreq.netlify.app,http://localhost:5500)
    CORS_ORIGINS = [
        origin.strip()
        for origin in os.getenv(
            "CORS_ORIGINS",
            "http://localhost:5500,http://127.0.0.1:5500,http://localhost:3000,http://localhost:5000,http://127.0.0.1:5000,capacitor://localhost,http://localhost",
        ).split(",")
        if origin.strip()
    ]

    # Google Gemini / ADK configuration
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    GOOGLE_GENAI_USE_VERTEXAI = os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "false").lower() == "true"
    GOOGLE_CLOUD_PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT", "").strip()
    GOOGLE_CLOUD_LOCATION = os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1").strip()

    # Optional search provider keys for live supplier research
    SERPER_API_KEY = os.getenv("SERPER_API_KEY", "").strip()
    GOOGLE_CSE_API_KEY = os.getenv("GOOGLE_CSE_API_KEY", "").strip()
    GOOGLE_CSE_CX = os.getenv("GOOGLE_CSE_CX", "").strip()
    ENABLE_LIVE_WEB_SEARCH = os.getenv("ENABLE_LIVE_WEB_SEARCH", "1") == "1"

    # Security / Demo flags
    ALLOW_DIRECT_PASSWORD_RESET = os.getenv("ALLOW_DIRECT_PASSWORD_RESET", "true").lower() == "true"
    AUTO_SEED_DEMO = os.getenv("AUTO_SEED_DEMO", "true").lower() == "true"

    GENERATED_DOCS_DIR = Path(os.getenv("GENERATED_DOCS_DIR", str(PROJECT_ROOT / "documents")))
