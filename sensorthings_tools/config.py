from __future__ import annotations

from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Service URL
    sta_base_url: str = ""

    # Auth
    sta_auth_type: Literal["none", "basic", "keycloak"] = "none"

    # Basic / Keycloak shared credentials
    sta_username: str = ""
    sta_password: str = ""

    # Keycloak-specific
    sta_keycloak_url: str = ""
    sta_keycloak_realm: str = ""
    sta_keycloak_client_id: str = ""
    sta_keycloak_client_secret: str = ""

    # Logging
    sta_log_file: str = "logs/sta.log"
    sta_verbose: bool = False

    @field_validator("sta_base_url", mode="before")
    @classmethod
    def strip_trailing_slash(cls, v: str) -> str:
        return v.rstrip("/") if v else v


def get_settings() -> Settings:
    return Settings()
