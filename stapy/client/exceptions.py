class STAClientError(Exception):
    """Raised when the SensorThings API returns an unexpected HTTP error."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class STANotFoundError(STAClientError):
    """Raised on HTTP 404 responses."""


class STAAuthError(STAClientError):
    """Raised on HTTP 401 or 403 responses."""
