"""Application configuration, environment-driven with safe local defaults."""

from __future__ import annotations

import os
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]

# Serverless hosts (Vercel) ship a read-only project bundle with a writable /tmp,
# so the SQLite file and stored media must live there instead of backend/data.
IS_SERVERLESS = bool(os.getenv("VERCEL") or os.getenv("VERCEL_ENV"))
RUNTIME_ROOT = Path(tempfile.gettempdir()) / "disasteriq" if IS_SERVERLESS else BACKEND_ROOT / "data"
RUNTIME_ROOT.mkdir(parents=True, exist_ok=True)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BACKEND_ROOT / ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    app_name: str = "DisasterIQ API"
    app_version: str = "1.0.0"
    environment: str = Field(default="development")
    debug: bool = False

    # Security
    secret_key: str = Field(
        default="disasteriq-local-development-secret-change-me",
        description="HS256 signing key. Override in production.",
    )
    access_token_ttl_minutes: int = 12 * 60
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:4173"
    rate_limit_per_minute: int = 240
    login_attempts_per_minute: int = 20

    # Storage / database
    database_url: str = f"sqlite:///{(RUNTIME_ROOT / 'disasteriq.db').as_posix()}"
    storage_dir: str = (RUNTIME_ROOT / "storage").as_posix()
    max_upload_mb: int = 512

    # Vision
    yolo_model_path: str = "yolov8n.pt"
    vision_conf_threshold: float = 0.30
    vision_iou_threshold: float = 0.5
    vision_frame_stride: int = 3

    # Optional Google integrations (all degrade gracefully when unset)
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.0-flash"
    google_maps_api_key: str = ""
    gcs_bucket: str = ""
    gee_project: str = ""
    firebase_project_id: str = ""
    firebase_credentials_json: str = ""

    # Demo
    seed_demo_data: bool = True
    demo_allow_reference_annotations: bool = True

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def storage_path(self) -> Path:
        p = Path(self.storage_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def llm_configured(self) -> bool:
        return bool(self.gemini_api_key or os.getenv("GOOGLE_API_KEY"))

    @property
    def maps_configured(self) -> bool:
        return bool(self.google_maps_api_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
