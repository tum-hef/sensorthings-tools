from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Any

import requests

from sensorthings_tools.auth.base import AuthProvider
from sensorthings_tools.models.query_params import QueryParams

from .exceptions import STAAuthError, STAClientError, STANotFoundError


class STAClient:
    """HTTP client for the OGC SensorThings API.

    Handles pagination (``@iot.nextLink``), auth delegation, and typed errors.
    """

    def __init__(
        self,
        base_url: str,
        auth: AuthProvider | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._logger = logger or logging.getLogger(__name__)

        self._session = requests.Session()
        self._session.headers.update(
            {"Content-Type": "application/json", "Accept": "application/json"}
        )
        if auth is not None:
            auth.apply(self._session)

    # ── Internals ─────────────────────────────────────────────────────────────

    def _url(self, path: str) -> str:
        return f"{self._base_url}/{path.lstrip('/')}"

    def _raise_for_status(self, response: requests.Response) -> None:
        if response.status_code == 404:
            raise STANotFoundError(
                f"Not found: {response.url}", status_code=404
            )
        if response.status_code in (401, 403):
            raise STAAuthError(
                f"Auth error ({response.status_code}): {response.url}",
                status_code=response.status_code,
            )
        if not response.ok:
            raise STAClientError(
                f"HTTP {response.status_code}: {response.text[:400]}",
                status_code=response.status_code,
            )

    def _paginate(
        self,
        url: str,
        params: dict[str, str] | None = None,
        max_results: int | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Yield entities across all server-driven pages.

        If *max_results* is given, iteration stops as soon as that many
        entities have been yielded, regardless of how many pages remain.
        """
        next_url: str | None = url
        first_page = True
        yielded = 0
        while next_url:
            if max_results is not None and yielded >= max_results:
                break
            self._logger.debug("Fetching page: %s", next_url)
            if first_page:
                resp = self._session.get(next_url, params=params, timeout=30)
                first_page = False
            else:
                # nextLink already encodes all query params; don't re-apply them
                resp = self._session.get(next_url, timeout=30)

            self._raise_for_status(resp)
            data = resp.json()

            # GeoJSON FeatureCollection responses use "features"; standard STA
            # responses use "value".
            entities = data.get("value") or data.get("features") or []
            for entity in entities:
                yield entity
                yielded += 1
                if max_results is not None and yielded >= max_results:
                    return

            next_url = data.get("@iot.nextLink")

    # ── Public API ────────────────────────────────────────────────────────────

    def get_root(self) -> dict[str, Any]:
        """Fetch the API service root document."""
        resp = self._session.get(self._base_url, timeout=30)
        self._raise_for_status(resp)
        return resp.json()

    def list(
        self,
        entity_set: str,
        params: QueryParams | None = None,
    ) -> list[dict[str, Any]]:
        """Return entities in *entity_set*, following pagination automatically.

        When *params.top* is set the result is hard-limited to that many
        entities client-side, so the limit is always respected regardless
        of whether the server honours ``$top``.
        """
        url = self._url(entity_set)
        query = params.to_dict() if params else {}
        max_results = params.top if params else None
        self._logger.debug("LIST %s params=%s max_results=%s",
                           url, query, max_results)
        return list(self._paginate(url, query or None, max_results=max_results))

    def get(
        self,
        entity_set: str,
        entity_id: int | str,
        params: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Fetch a single entity by its ``@iot.id``."""
        url = self._url(f"{entity_set}({entity_id})")
        self._logger.debug("GET %s params=%s", url, params)
        resp = self._session.get(url, params=params, timeout=30)
        self._raise_for_status(resp)
        return resp.json()

    def create(
        self,
        entity_set: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """POST a new entity and return the created entity dict.

        FROST-Server (and some other STA implementations) return HTTP 201 with
        an empty body and a ``Location`` header pointing to the new entity.
        When the response body is empty we follow that header to fetch and
        return the created entity.
        """
        url = self._url(entity_set)
        self._logger.debug("POST %s", url)
        resp = self._session.post(url, json=payload, timeout=30)
        self._raise_for_status(resp)
        if not resp.content:
            location = resp.headers.get("Location")
            if location:
                self._logger.debug(
                    "Empty 201 body; fetching from Location: %s", location)
                entity_resp = self._session.get(location, timeout=30)
                self._raise_for_status(entity_resp)
                return entity_resp.json()
            return {}
        return resp.json()

    def delete(self, entity_set: str, entity_id: int | str) -> None:
        """Delete the entity with the given ``@iot.id``."""
        url = self._url(f"{entity_set}({entity_id})")
        self._logger.debug("DELETE %s", url)
        resp = self._session.delete(url, timeout=30)
        self._raise_for_status(resp)

    def patch(
        self,
        entity_set: str,
        entity_id: int | str,
        payload: dict[str, Any],
    ) -> None:
        """PATCH (partial update) an existing entity."""
        url = self._url(f"{entity_set}({entity_id})")
        self._logger.debug("PATCH %s", url)
        resp = self._session.patch(url, json=payload, timeout=30)
        self._raise_for_status(resp)
