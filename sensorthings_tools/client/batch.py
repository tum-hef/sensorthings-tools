from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from sensorthings_tools.models.batch import BatchRequest, BatchResult
from sensorthings_tools.models.query_params import QueryParams


class Batch:
    """A list of requests to send to the server in a single HTTP call.

    Requests that share a *group* succeed or fail together. Within a group, a
    later request can refer to an entity from an earlier one as ``$<id>``.

    Follows the FROST-Server JSON batch extension:
    https://fraunhoferiosb.github.io/FROST-Server/extensions/JsonBatchRequest.html
    """

    def __init__(self) -> None:
        self.requests: list[BatchRequest] = []

    # ── Building ──────────────────────────────────────────────────────────────

    def add(
        self,
        method: str,
        url: str,
        body: Any | None = None,
        *,
        id: str | None = None,
        group: str | None = None,
        if_: str | None = None,
        headers: dict[str, Any] | None = None,
    ) -> str:
        """Append a request and return its id.

        *url* is relative to the service root and must not be percent-encoded.
        """
        try:
            request = BatchRequest(
                id=self._next_id() if id is None else id,
                method=method, url=url, body=body,
                group=group, if_=if_, headers=headers,
            )
        except ValidationError as exc:
            raise ValueError(_describe(exc, len(self.requests))) from exc
        self.requests.append(request)
        return request.id

    def get(
        self,
        entity_set: str,
        entity_id: int | str | None = None,
        params: QueryParams | None = None,
        **options: Any,
    ) -> str:
        """Add a query for one entity, or for a page of an entity set."""
        url = entity_set if entity_id is None else f"{entity_set}({entity_id})"
        if params:
            # FROST-Server does not decode URLs inside a batch, so send as is.
            query = "&".join(f"{k}={v}" for k, v in params.to_dict().items())
            url = f"{url}?{query}" if query else url
        return self.add("get", url, **options)

    def create(self, entity_set: str, payload: dict[str, Any], **options: Any) -> str:
        """Add the creation of an entity."""
        return self.add("post", entity_set, payload, **options)

    def patch(
        self, entity_set: str, entity_id: int | str, payload: dict[str, Any], **options: Any
    ) -> str:
        """Add a partial update of an entity."""
        return self.add("patch", f"{entity_set}({entity_id})", payload, **options)

    def delete(self, entity_set: str, entity_id: int | str, **options: Any) -> str:
        """Add the deletion of an entity."""
        return self.add("delete", f"{entity_set}({entity_id})", **options)

    @classmethod
    def from_json(cls, data: Any) -> Batch:
        """Build a batch from parsed JSON: ``{"requests": [...]}`` or a bare list.

        Raises ValueError if the JSON does not describe a valid batch.
        """
        items = data.get("requests") if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise ValueError('Expected a JSON object with a "requests" list.')
        batch = cls()
        # Ids the file uses, so that generated ones never clash with them.
        taken = {str(i["id"]) for i in items if isinstance(i, dict) and "id" in i}
        for index, item in enumerate(items):
            if isinstance(item, dict) and "id" not in item:
                item = {"id": batch._next_id(taken), **item}
            try:
                batch.requests.append(BatchRequest.model_validate(item))
            except ValidationError as exc:
                raise ValueError(_describe(exc, index)) from exc
        batch.validate()
        return batch

    def _next_id(self, taken: set[str] | None = None) -> str:
        used = {r.id for r in self.requests} | (taken or set())
        number = len(self.requests) + 1
        while f"r{number}" in used:
            number += 1
        return f"r{number}"

    # ── Sending ───────────────────────────────────────────────────────────────

    def validate(self) -> None:
        """Raise ValueError for mistakes that the server would not report."""
        if not self.requests:
            raise ValueError("The batch contains no requests.")

        seen_groups: set[str] = set()
        current: str | None = None
        ids: set[str] = set()
        for index, request in enumerate(self.requests):
            if request.group is None or request.group != current:
                # The server starts a new transaction here.
                if request.group in seen_groups:
                    raise ValueError(
                        f"Request {index + 1}: the requests of group "
                        f"'{request.group}' must be next to each other, "
                        "otherwise they do not succeed or fail together.")
                current = request.group
                ids = set()
                if current is not None:
                    seen_groups.add(current)
            if request.if_ is not None:
                ref = request.if_.strip().removeprefix("not ").strip().removeprefix("$")
                if ref not in ids:
                    raise ValueError(
                        f"Request {index + 1}: \"if\" refers to '{ref}', which is "
                        "not an earlier request in the same group.")
            ids.add(request.id)

    def to_dict(self) -> dict[str, Any]:
        return {"requests": [r.to_dict() for r in self.requests]}

    def match(self, responses: list[dict[str, Any]]) -> list[BatchResult]:
        """Pair the server's responses with the requests, and detect rollbacks."""
        results = [
            BatchResult(
                request=request,
                status=response.get("status", 0),
                body=response.get("body"),
                location=response.get("location")
                or (response.get("headers") or {}).get("Location"),
            )
            for request, response in zip(self.requests, self._align(responses))
        ]
        # A failure undoes the whole group, but the server still reports the
        # requests before it as successful.
        failed = {r.request.group for r in results if not r.ok} - {None}
        for result in results:
            if result.ok and result.request.group in failed and result.request.method != "get":
                result.rolled_back = True
        return results

    def _align(self, responses: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Return one response per request, in request order."""
        # FROST-Server answers in order, and leaves out the id of some failures.
        in_order = all(
            response.get("id") in (None, request.id)
            for request, response in zip(self.requests, responses)
        )
        if in_order:
            aligned = responses[:len(self.requests)]
            return aligned + [{}] * (len(self.requests) - len(aligned))

        remaining = list(responses)
        aligned = []
        for request in self.requests:
            found = next((r for r in remaining if r.get("id") == request.id), None)
            if found is not None:
                remaining.remove(found)
            aligned.append(found or {})
        return aligned


def _describe(exc: ValidationError, index: int) -> str:
    problems = "; ".join(
        f"{'.'.join(str(p) for p in e['loc']) or 'request'}: {e['msg']}"
        for e in exc.errors()
    )
    return f"Request {index + 1}: {problems}"
