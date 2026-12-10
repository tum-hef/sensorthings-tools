from __future__ import annotations

from typing import TYPE_CHECKING

from .base import AuthProvider
from .basic import BasicAuthProvider
from .keycloak import KeycloakPasswordAuth

if TYPE_CHECKING:
    from sensorthings_tools.config import Settings


def create_auth(settings: "Settings") -> AuthProvider | None:
    """Instantiate the correct AuthProvider from the given Settings.

    Returns None when auth type is 'none'.
    """
    auth_type = settings.sta_auth_type

    if auth_type == "basic":
        return BasicAuthProvider(
            username=settings.sta_username,
            password=settings.sta_password,
        )

    if auth_type == "keycloak":
        return KeycloakPasswordAuth(
            keycloak_url=settings.sta_keycloak_url,
            realm=settings.sta_keycloak_realm,
            client_id=settings.sta_keycloak_client_id,
            username=settings.sta_username,
            password=settings.sta_password,
            client_secret=settings.sta_keycloak_client_secret,
        )

    return None
