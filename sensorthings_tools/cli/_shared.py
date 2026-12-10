from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, NoReturn
from zoneinfo import ZoneInfo

import typer
from rich.markup import escape

from sensorthings_tools.cli.context import CLIContext
from sensorthings_tools.cli.output import print_error
from sensorthings_tools.client.base import STAClient
from sensorthings_tools.client.batch import Batch
from sensorthings_tools.client.exceptions import STAClientError
from sensorthings_tools.models.query_params import QueryParams


def get_cli_context(ctx: typer.Context) -> CLIContext:
    """Retrieve the CLIContext stored in the Typer context object."""
    return ctx.obj  # type: ignore[return-value]


def load_payload(data: str | None, file: Path | None) -> dict[str, Any]:
    """Parse JSON payload from --data string or --file path.

    Raises typer.BadParameter if neither or both are provided, or if the JSON
    is invalid.
    """
    if data is None and file is None:
        raise typer.BadParameter("Provide either --data or --file.")
    if data is not None and file is not None:
        raise typer.BadParameter(
            "Provide only one of --data or --file, not both.")

    if data is not None:
        raw = data
    else:
        try:
            # type: ignore[arg-type]
            raw = Path(file).read_text(encoding="utf-8-sig")
        except OSError as exc:
            raise typer.BadParameter(f"Cannot read file: {exc}") from exc

    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise typer.BadParameter(f"Invalid JSON: {exc}") from exc


def make_query_params(
    filter: str | None = None,
    select: str | None = None,
    expand: str | None = None,
    top: int | None = None,
    skip: int | None = None,
    count: bool | None = None,
    orderby: str | None = None,
    result_format: str | None = None,
) -> QueryParams | None:
    """Build a QueryParams object; returns None when no option is set."""
    if all(v is None for v in (filter, select, expand, top, skip, count, orderby, result_format)):
        return None
    return QueryParams(
        filter=filter,
        select=select,
        expand=expand,
        top=top,
        skip=skip,
        count=count,
        orderby=orderby,
        result_format=result_format,
    )


def fail(message: str) -> NoReturn:
    """Print an error and exit."""
    print_error(escape(message))
    raise typer.Exit(1)


def load_timezone(name: str | None) -> ZoneInfo | None:
    """Return the time zone called *name*, or exit if there is none."""
    try:
        return ZoneInfo(name) if name else None
    except (KeyError, ValueError, OSError):
        fail(f"Unknown time zone '{name}'.")


def fetch_datastreams(client: STAClient, ids: list[str]) -> dict[str, dict[str, Any]]:
    """Return the Datastreams that exist, by id."""
    if not ids:
        return {}
    batch = Batch()
    for stream in ids:
        batch.add("get", f"Datastreams({entity_key(stream)})?$select=id,name,observationType")
    found = {}
    for stream, result in zip(ids, client.batch(batch)):
        if result.ok and isinstance(result.body, dict):
            found[stream] = result.body
        elif result.status not in (400, 404):
            raise STAClientError(f"Cannot read Datastream {stream}: {result.error}")
    return found


def entity_key(entity_id: str) -> str:
    """Return *entity_id* as written in a URL: numbers plain, text in quotes."""
    if entity_id.isdecimal():
        return entity_id
    return "'" + entity_id.strip("'").replace("'", "''") + "'"
