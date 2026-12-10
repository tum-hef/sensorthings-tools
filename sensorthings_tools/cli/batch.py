from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.markup import escape
from rich.table import Table

from sensorthings_tools.cli._shared import get_cli_context, load_payload
from sensorthings_tools.cli.output import console, print_entity, print_error, print_success
from sensorthings_tools.client.batch import Batch
from sensorthings_tools.client.exceptions import STAClientError
from sensorthings_tools.models.batch import BatchResult


def run_batch(
    ctx: typer.Context,
    data: Annotated[Optional[str], typer.Option(
        "--data", "-d", help="JSON batch string")] = None,
    file: Annotated[Optional[Path], typer.Option(
        "--file", "-F", help="Path to JSON batch file")] = None,
    output: Annotated[Optional[Path], typer.Option(
        "--output", "-o", help="Write responses to a JSON file")] = None,
    yes: Annotated[bool, typer.Option(
        "--yes", "-y", help="Skip confirmation prompt for deletes")] = False,
) -> None:
    """Send several requests to the server in one call (JSON batch).

    Exits with status 1 if any of the requests fails.
    """
    cli_ctx = get_cli_context(ctx)
    try:
        batch = Batch.from_json(load_payload(data, file))
    except (typer.BadParameter, ValueError) as exc:
        print_error(escape(str(exc)))
        raise typer.Exit(1)

    deletes = sum(r.method == "delete" for r in batch.requests)
    if deletes and not yes:
        typer.confirm(f"This batch contains {deletes} delete request(s). Continue?", abort=True)

    try:
        results = cli_ctx.client.batch(batch)
    except STAClientError as exc:
        print_error(escape(str(exc)))
        raise typer.Exit(1)

    _print_results(results)
    if output:
        payload = {"responses": [r.to_dict() for r in results]}
        output.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        print_success(f"Wrote {len(results)} responses to {escape(str(output))}")
    else:
        for result in results:
            if result.request.method == "get" and isinstance(result.body, dict):
                print_entity(result.body, title=escape(f"{result.request.id}: {result.request.url}"))

    failed = sum(not r.ok for r in results)
    if failed:
        print_error(f"{failed} of {len(results)} requests were not applied.")
        raise typer.Exit(1)
    print_success(f"{len(results)} of {len(results)} requests succeeded.")


def _print_results(results: list[BatchResult]) -> None:
    table = Table(title=f"Batch ({len(results)} requests)")
    for header in ("ID", "Method", "URL", "Status", "Result"):
        table.add_column(header, overflow="fold")
    for result in results:
        request = result.request
        table.add_row(
            escape(request.id),
            request.method.upper(),
            escape(request.url),
            f"[{'green' if result.ok else 'red'}]{result.status or '-'}[/]",
            escape(_summary(result)),
        )
    console.print(table)


def _summary(result: BatchResult) -> str:
    if result.rolled_back:
        return "Rolled back: another request in the group failed."
    if result.status == 0:
        return "No response from the server."
    if isinstance(result.body, str):
        return result.body
    if not result.ok:
        return json.dumps(result.body, ensure_ascii=False) if result.body else "Failed."
    if result.location:
        return result.location.rsplit("/", 1)[-1]
    if isinstance(result.body, dict) and isinstance(result.body.get("value"), list):
        return f"{len(result.body['value'])} found"
    return ""
