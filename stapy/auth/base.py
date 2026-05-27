from __future__ import annotations

from abc import ABC, abstractmethod

import requests


class AuthProvider(ABC):
    """Abstract base class for SensorThings API authentication providers."""

    @abstractmethod
    def apply(self, session: requests.Session) -> None:
        """Apply this authentication strategy to the given requests Session."""
        ...
