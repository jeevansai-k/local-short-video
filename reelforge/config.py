"""Bootstrap configuration (environment variables / `.env`).

Runtime-editable options (mode, model selection, engine URLs...) live in the
database and are modelled by :class:`reelforge.schemas.settings.AppSettings`.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parent.parent


def _env_file() -> str | None:
    candidate = Path(os.environ.get("RF_ENV_FILE", REPO_ROOT / ".env"))
    return str(candidate) if candidate.is_file() else None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RF_", env_file=_env_file(), extra="ignore")

    host: str = "127.0.0.1"
    port: int = Field(8000, ge=1, le=65535)
    allow_lan: bool = False
    open_browser: bool = True
    dev: bool = False

    home: Path = REPO_ROOT
    projects_dir: Path = Path("projects")
    data_dir: Path = Path("data")
    models_dir: Path = Path("models")
    frontend_dist: Path = Path("frontend/dist")

    autostart_worker: bool = True
    recycle_worker: bool | None = None
    mock_delay_scale: float = Field(1.0, ge=0.0, le=10.0)

    offline: bool = False
    allow_remote_backends: bool = False

    ffmpeg_path: str | None = None
    ffprobe_path: str | None = None

    log_level: str = "INFO"

    hf_token: SecretStr | None = Field(default=None, validation_alias=AliasChoices("HF_TOKEN", "RF_HF_TOKEN"))

    @field_validator("recycle_worker", "ffmpeg_path", "ffprobe_path", mode="before")
    @classmethod
    def _empty_to_none(cls, v):
        if isinstance(v, str) and v.strip() == "":
            return None
        return v

    @field_validator("hf_token", mode="before")
    @classmethod
    def _empty_token(cls, v):
        if isinstance(v, str) and v.strip() == "":
            return None
        return v

    # ----------------------------------------------------------------- paths
    def _resolve(self, p: Path) -> Path:
        p = Path(os.path.expandvars(str(p))).expanduser()
        if not p.is_absolute():
            p = self.home / p
        return p.resolve()

    @property
    def projects_path(self) -> Path:
        return self._resolve(self.projects_dir)

    @property
    def data_path(self) -> Path:
        return self._resolve(self.data_dir)

    @property
    def models_path(self) -> Path:
        return self._resolve(self.models_dir)

    @property
    def frontend_path(self) -> Path:
        return self._resolve(self.frontend_dist)

    @property
    def db_path(self) -> Path:
        return self.data_path / "reelforge.db"

    @property
    def logs_path(self) -> Path:
        return self.data_path / "logs"

    @property
    def cache_path(self) -> Path:
        return self.data_path / "cache"

    @property
    def locks_path(self) -> Path:
        return self.data_path / "locks"

    def ensure_dirs(self) -> None:
        for p in (self.projects_path, self.data_path, self.models_path, self.logs_path,
                  self.cache_path, self.locks_path):
            p.mkdir(parents=True, exist_ok=True)

    @property
    def base_url(self) -> str:
        host = "127.0.0.1" if self.host in ("0.0.0.0", "::") else self.host
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return f"http://{host}:{self.port}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
