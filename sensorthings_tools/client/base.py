from __future__ import annotations

import builtins
import logging
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlsplit

import requests

from sensorthings_tools.auth.base import AuthProvider
from sensorthings_tools.models.batch import BatchResult
from sensorthings_tools.models.query_params import QueryParams

from .batch import Batch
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

    def _next_page(self, link: str) -> str:
        """Return a nextLink as a URL on the configured server.

        Servers behind a proxy can be set up with a wrong service root, so that
        their links lead elsewhere.
        """
        if link.startswith(f"{self._base_url}/"):
            return link
        version = urlsplit(self._base_url).path.rstrip("/").rsplit("/", 1)[-1]
        _, found, rest = link.partition(f"/{version}/")
        return self._url(rest) if version and found else link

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

            link = data.get("@iot.nextLink")
            next_url = self._next_page(link) if link else None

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
        page_size: int | None = None,
    ) -> list[dict[str, Any]]:
        """Return entities in *entity_set*, following pagination automatically.

        When *params.top* is set the result is hard-limited to that many
        entities client-side, so the limit is always respected regardless
        of whether the server honours ``$top``. *page_size* asks for larger
        pages without limiting the result; the server may send smaller ones.
        """
        url = self._url(entity_set)
        query = params.to_dict() if params else {}
        if page_size is not None:
            query.setdefault("$top", str(page_size))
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

    def batch(self, batch: Batch, timeout: float = 300) -> builtins.list[BatchResult]:
        """Send *batch* in a single call and return one result per request.

        A failing request does not raise: check ``ok`` on each result. Raises
        STAClientError if the batch as a whole could not be processed, and
        ValueError if it is invalid.
        """
        batch.validate()
        url = self._url("$batch")
        self._logger.debug("BATCH %s requests=%d", url, len(batch.requests))
        try:
            # Following a redirect would turn the POST into a GET, and take
            # whatever page it leads to as the answer.
            resp = self._session.post(
                url, json=batch.to_dict(), timeout=timeout, allow_redirects=False)
        except requests.ConnectTimeout as exc:
            raise STAClientError(f"Could not connect to {url}") from exc
        except requests.Timeout as exc:
            raise STAClientError(
                f"No answer within {timeout:g} seconds. The server may still "
                "apply the batch; check before sending it again."
            ) from exc
        except requests.RequestException as exc:
            raise STAClientError(f"Batch request failed: {exc}") from exc

        if resp.is_redirect:
            target = urlsplit(resp.headers["Location"])
            raise STAClientError(
                f"The server redirected the batch to {target.scheme}://{target.netloc}"
                f"{target.path}. It may require a login, or a different base URL.",
                status_code=resp.status_code,
            )
        if resp.status_code in (404, 405, 415, 501):
            raise STAClientError(
                f"The server does not seem to support JSON batch requests "
                f"(HTTP {resp.status_code} from {url}).",
                status_code=resp.status_code,
            )
        self._raise_for_status(resp)

        try:
            return batch.match(resp.json()["responses"])
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise STAClientError(
                "The server sent an unreadable answer. Some requests may have "
                "been applied; check before sending the batch again."
            ) from exc
