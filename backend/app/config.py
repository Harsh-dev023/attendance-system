from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent

DEFAULT_SECRET = "dev-secret-change-me"
DEFAULT_ADMIN_PASSWORD = "admin"
DEFAULT_WORKER_KEY = "change-me"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "development"  # "production" refuses to start with default secrets

    database_url: str = f"sqlite:///{ROOT / 'attendance.db'}"
    # "migrate": run Alembic migrations on start-up. "create": create_all (tests, quick demos).
    db_init: str = "migrate"  # migrate (Alembic upgrade at start-up) | create (create_all, tests) | skip
    redis_url: str | None = None

    secret_key: str = DEFAULT_SECRET
    # Only used to create the first admin when the users table is empty.
    admin_username: str = "admin"
    admin_password: str = DEFAULT_ADMIN_PASSWORD
    access_token_minutes: int = 30
    refresh_token_days: int = 7
    cookie_secure: bool = False  # set true behind HTTPS
    login_max_failures: int = 5
    login_window_s: int = 300

    # Shared worker key for quick set-up. Empty disables it, so only per-camera keys work.
    worker_api_key: str = DEFAULT_WORKER_KEY

    models_dir: Path = ROOT / "models"
    media_dir: Path = ROOT / "media"
    max_photo_mb: int = 10
    # Fernet key (python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())").
    # When set, enrolment photos are encrypted at rest.
    photo_encryption_key: str | None = None
    keep_photos: bool = True
    require_consent: bool = True
    retention_inactive_days: int = 365

    # Recognition (backend side: kiosk and enrolment checks)
    match_threshold: float = 0.40
    match_margin: float = 0.05
    kiosk_confirm_frames: int = 3
    # Kiosk liveness: "challenge" asks the person to turn their head left and right (a flat photo
    # can't do this); "off" skips it. CCTV workers have no liveness check: see docs/adr/0005-liveness.md.
    liveness_mode: str = "challenge"
    challenge_min_yaw: float = 0.25
    challenge_max_frames: int = 30  # about 7 s at the kiosk's 4 frames per second
    # What a failed liveness check does: flag = still mark attendance but highlight it for review;
    # enforce = no attendance. Start with flag and review the flags before enforcing.
    liveness_action: str = "flag"
    preprocess: str = "off"  # off | clahe  (must match the workers)

    timezone: str = "Asia/Kolkata"
    # Defaults for people without a group, and for new groups.
    on_time_until: str = "09:30"
    late_until: str = "12:00"
    school_days: str = "01234"  # Monday=0 ... Sunday=6
    cooldown_minutes: int = 10
    camera_offline_after_s: int = 60

    cors_origins: str = "http://localhost:5173,http://localhost:8080"

    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str = "attendance@localhost"

    def insecure_defaults(self) -> list[str]:
        bad = []
        if self.secret_key == DEFAULT_SECRET or len(self.secret_key) < 32:
            bad.append("SECRET_KEY (use 32+ random characters)")
        if self.admin_password == DEFAULT_ADMIN_PASSWORD:
            bad.append("ADMIN_PASSWORD")
        if self.worker_api_key == DEFAULT_WORKER_KEY:
            bad.append("WORKER_API_KEY (set a strong value, or empty to use per-camera keys only)")
        return bad


@lru_cache
def get_settings() -> Settings:
    return Settings()
