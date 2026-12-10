from __future__ import annotations

import requests

from .base import AuthProvider


class BasicAuthProvider(AuthProvider):
    """HTTP Basic authentication provider."""

    def __init__(self, username: str, password: str) -> None:
        self._username = username
        self._password = password

    def apply(self, session: requests.Session) -> None:
        session.auth = requests.auth.HTTPBasicAuth(self._username, self._password)
