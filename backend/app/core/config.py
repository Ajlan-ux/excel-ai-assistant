from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Excel AI Assistant"
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    app_password: str = ""
    auth_mode: str = "single"
    jwt_secret_key: str = ""
    allow_remote_clients: bool = False
    auto_migrate: bool = True
    database_url: str = "sqlite:///./excel_ai.db"
    storage_root: str = "storage"
    max_upload_bytes: int = 50 * 1024 * 1024
    ai_provider: str = "openai"
    ai_enabled: bool = True
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    ai_api_base_url: str = ""
    ai_request_timeout_seconds: float = Field(default=20.0, gt=0, le=120)
    session_ttl_hours: int = Field(default=8, ge=1, le=24)
    ai_monthly_request_limit: int = Field(default=100, ge=1, le=100000)
    ai_admin_bypass_quota: bool = True
    audit_retention_days: int = Field(default=365, ge=1, le=3650)
    mfa_encryption_key: str = ""
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://tauri.localhost"

    model_config = SettingsConfigDict(env_file=".env", case_sensitive=False)

    @property
    def storage_path(self) -> Path:
        return (Path(__file__).resolve().parents[3] / self.storage_root).resolve()

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


settings = Settings()
