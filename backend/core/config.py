import os
from pathlib import Path
from pydantic_settings import BaseSettings
from pydantic import ConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]

class Settings(BaseSettings):
    model_config = ConfigDict(env_file=".env", extra="allow")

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
