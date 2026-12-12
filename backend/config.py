import os
import logging
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

DEFAULT_SECRET_KEY = "loonatic-dev-secret-change-me"
LEGACY_DEFAULT_SECRET_KEYS = frozenset(
    {
        DEFAULT_SECRET_KEY,
        "autofin-dev-secret-change-me",
        "clawfin-dev-secret-change-me",
    }
)
logger = logging.getLogger("loonatic.config")


def getenv(name: str, default: str = "") -> str:
    """Read Loonatic env vars with compatibility fallbacks for AutoFin and ClawFin installs."""
    for candidate in (
        name,
        name.replace("LOONATIC_", "AUTOFIN_", 1),
        name.replace("LOONATIC_", "CLAWFIN_", 1),
    ):
        value = os.getenv(candidate)
        if value is not None:
            return value
    return default


class Settings:
    """App configuration from environment variables."""

    # Database
    DB_PATH: str = getenv("LOONATIC_DB_PATH", str(Path.home() / ".loonatic" / "loonatic.db"))

    # Auth
    PASSWORD: str = getenv("LOONATIC_PASSWORD", "")
    SECRET_KEY: str = getenv("LOONATIC_SECRET_KEY", DEFAULT_SECRET_KEY)
    TOKEN_EXPIRE_HOURS: int = int(getenv("LOONATIC_TOKEN_EXPIRE_HOURS", "72"))
    AUTOMATION_TOKEN: str = getenv("LOONATIC_AUTOMATION_TOKEN", "")

    # SimpleFin
    SIMPLEFIN_ACCESS_URL: str = getenv("LOONATIC_SIMPLEFIN_ACCESS_URL", "")
    SIMPLEFIN_STALE_DAYS: int = int(getenv("LOONATIC_SIMPLEFIN_STALE_DAYS", "3"))

    # AI — direct OpenAI-compatible HTTP calls via httpx (no litellm)
    AI_PROVIDER: str = getenv("LOONATIC_AI_PROVIDER", "ollama")  # ollama, openai, anthropic
    AI_MODEL: str = getenv("LOONATIC_AI_MODEL", "llama3.1")
    AI_API_KEY: str = getenv("LOONATIC_AI_API_KEY", "")
    AI_BASE_URL: str = getenv("LOONATIC_AI_BASE_URL", "http://localhost:11434")  # Ollama default

    # Server
    HOST: str = getenv("LOONATIC_HOST", "0.0.0.0")
    PORT: int = int(getenv("LOONATIC_PORT", "8000"))
    CORS_ORIGINS: list[str] = getenv(
        "LOONATIC_CORS_ORIGINS",
        "http://localhost:5173,http://localhost:5174,http://localhost:5175,http://localhost:3000",
    ).split(",")


settings = Settings()


def secret_key_is_default(value: str | None = None) -> bool:
    """Return whether the configured signing key is missing or a known dev default."""
    key = settings.SECRET_KEY if value is None else value
    return not key or key in LEGACY_DEFAULT_SECRET_KEYS


def warn_if_default_secret() -> bool:
    """Log a safe startup warning when JWT/encryption still use the dev key."""
    if secret_key_is_default():
        logger.warning(
            "LOONATIC_SECRET_KEY is unset or still the development default; "
            "set a unique random value before storing financial data."
        )
        return True
    return False
