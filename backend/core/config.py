import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]

class Settings(BaseSettings):
    # SettingsConfigDict, not pydantic's plain ConfigDict: BaseSettings only
    # honours its own config type, and without it the .env file is not read --
    # which would silently leave DATABASE_URL and GROQ_API_KEY unset.
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="allow",
    )

    PROJECT_NAME: str = "LY FoodGuard"
    API_V1_STR: str = "/api"
    
    # Security
    SECRET_KEY: str = os.getenv("SECRET_KEY", "foodguard-super-secret-production-mvp-key-32chars-min-length-safe")
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days
    COOKIE_NAME: str = "foodguard_session"
    
    # Database
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL",
        f"sqlite:///{ROOT_DIR / 'foodguard.db'}"
    )
    
    # Storage
    STORAGE_DIR: Path = ROOT_DIR / "storage"
    EVIDENCE_DIR: Path = ROOT_DIR / "storage" / "evidence"
    MENU_IMAGES_DIR: Path = ROOT_DIR / "storage" / "menu"
    RESTAURANT_IMAGES_DIR: Path = ROOT_DIR / "storage" / "restaurants"
    
    # LLM orchestrator (Groq). Absent key is not fatal: the complaint chat
    # falls back to its deterministic path. See llm_orchestrator (Phase 5).
    GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "")
    GROQ_MODEL: str = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
    GROQ_TIMEOUT_SECONDS: float = 20.0

    # File upload limits
    MAX_FILE_SIZE_BYTES: int = 10 * 1024 * 1024  # 10 MB
    ALLOWED_IMAGE_MIMES: list[str] = ["image/jpeg", "image/png", "image/webp"]
    ALLOWED_IMAGE_EXTS: list[str] = [".jpg", ".jpeg", ".png", ".webp"]

settings = Settings()

# Ensure storage directories exist inside project root
settings.STORAGE_DIR.mkdir(parents=True, exist_ok=True)
settings.EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
settings.MENU_IMAGES_DIR.mkdir(parents=True, exist_ok=True)
settings.RESTAURANT_IMAGES_DIR.mkdir(parents=True, exist_ok=True)
