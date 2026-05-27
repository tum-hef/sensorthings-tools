from __future__ import annotations

import time

import requests
import requests.auth

from .base import AuthProvider


class _BearerAuth(requests.auth.AuthBase):
    """requests AuthBase that injects a Bearer token, refreshing it when needed."""

    def __init__(self, provider: KeycloakPasswordAuth) -> None:
        self._provider = provider

    def __call__(self, r: requests.PreparedRequest) -> requests.PreparedRequest:
        self._provider._ensure_token()
        r.headers["Authorization"] = f"Bearer {self._provider._access_token}"
        return r


class KeycloakPasswordAuth(AuthProvider):
    """Keycloak password grant authentication provider.

    Fetches an access token using the Resource Owner Password Credentials grant,
    caches it in memory, and transparently refreshes it before expiry.
    """

    def __init__(
        self,
        keycloak_url: str,
        realm: str,
        client_id: str,
        username: str,
        password: str,
        client_secret: str = "",
    ) -> None:
        self._token_url = (
            f"{keycloak_url.rstrip('/')}/realms/{realm}"
            "/protocol/openid-connect/token"
        )
        self._client_id = client_id
        self._username = username
        self._password = password
        self._client_secret = client_secret

        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self._expires_at: float = 0.0

    # ── Token management ──────────────────────────────────────────────────────

    def _fetch_token(self) -> None:
        """Authenticate with username + password to obtain a new token pair."""
        data: dict[str, str] = {
            "grant_type": "password",
            "client_id": self._client_id,
            "username": self._username,
            "password": self._password,
        }
        if self._client_secret:
            data["client_secret"] = self._client_secret

        resp = requests.post(self._token_url, data=data, timeout=30)
        resp.raise_for_status()
        self._store_token(resp.json())

    def _refresh(self) -> None:
        """Use the refresh token to obtain a new access token."""
        if not self._refresh_token:
            self._fetch_token()
            return

        data: dict[str, str] = {
            "grant_type": "refresh_token",
            "client_id": self._client_id,
            "refresh_token": self._refresh_token,
        }
        if self._client_secret:
            data["client_secret"] = self._client_secret

        try:
            resp = requests.post(self._token_url, data=data, timeout=30)
            resp.raise_for_status()
        except requests.HTTPError:
            # Refresh token expired or revoked — fall back to full auth
            self._refresh_token = None
            self._fetch_token()
            return

        self._store_token(resp.json())

    def _store_token(self, token_data: dict) -> None:
        self._access_token = token_data["access_token"]
        self._refresh_token = token_data.get("refresh_token", self._refresh_token)
        expires_in = int(token_data.get("expires_in", 300))
        # Refresh 30 s before the token actually expires
        self._expires_at = time.monotonic() + expires_in - 30

    def _ensure_token(self) -> None:
        """Obtain or refresh the access token if necessary."""
        if self._access_token is None or time.monotonic() >= self._expires_at:
            if self._refresh_token:
                self._refresh()
            else:
                self._fetch_token()

    # ── AuthProvider ──────────────────────────────────────────────────────────

    def apply(self, session: requests.Session) -> None:
        session.auth = _BearerAuth(self)
