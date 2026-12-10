from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import typer

from sensorthings_tools.cli.context import CLIContext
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
