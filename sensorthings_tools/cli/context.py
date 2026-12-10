from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from sensorthings_tools.auth.factory import create_auth
from sensorthings_tools.client.base import STAClient
from sensorthings_tools.config import Settings, get_settings
from sensorthings_tools.logger import get_logger


@dataclass
class CLIContext:
    settings: Settings
    client: STAClient
    verbose: bool
    logger: logging.Logger


def build_context(
    base_url: str | None = None,
    auth_type: str | None = None,
    username: str | None = None,
    password: str | None = None,
    keycloak_url: str | None = None,
    realm: str | None = None,
    client_id: str | None = None,
    client_secret: str | None = None,
    verbose: bool | None = None,
) -> CLIContext:
    """Load Settings from env/.env then apply any non-None CLI overrides."""
    settings = get_settings()

    overrides: dict[str, Any] = {}
    if base_url is not None:
        overrides["sta_base_url"] = base_url.rstrip("/")
    if auth_type is not None:
        overrides["sta_auth_type"] = auth_type
    if username is not None:
        overrides["sta_username"] = username
    if password is not None:
        overrides["sta_password"] = password
    if keycloak_url is not None:
        overrides["sta_keycloak_url"] = keycloak_url
    if realm is not None:
        overrides["sta_keycloak_realm"] = realm
    if client_id is not None:
        overrides["sta_keycloak_client_id"] = client_id
    if client_secret is not None:
        overrides["sta_keycloak_client_secret"] = client_secret
    if verbose is not None:
        overrides["sta_verbose"] = verbose

    if overrides:
        settings = settings.model_copy(update=overrides)

    effective_verbose = settings.sta_verbose
    log = get_logger("sensorthings_tools", settings.sta_log_file,
                     verbose=effective_verbose)
    auth = create_auth(settings)
    client = STAClient(settings.sta_base_url, auth=auth, logger=log)

    return CLIContext(
        settings=settings,
        client=client,
        verbose=effective_verbose,
        logger=log,
    )
