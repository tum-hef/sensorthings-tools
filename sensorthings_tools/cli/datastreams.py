from __future__ import annotations

from pathlib import Path
from typing import Annotated, Optional

import typer

from sensorthings_tools.cli._shared import get_cli_context, load_payload, make_query_params
from sensorthings_tools.cli.output import OutputFormat, print_entity, print_entity_table, print_error, print_success, write_output
from sensorthings_tools.client.entity_sets import EntitySet
from sensorthings_tools.client.exceptions import STAClientError

ENTITY_SET = EntitySet.DATASTREAMS.value

datastreams_app = typer.Typer(
    name="datastream", help="Manage Datastream entities.")


@datastreams_app.command("list")
def list_datastreams(
    ctx: typer.Context,
    filter: Annotated[Optional[str], typer.Option(
        "--filter", "-f", help="OData $filter expression")] = None,
    select: Annotated[Optional[str], typer.Option(
        "--select", help="OData $select fields")] = None,
    expand: Annotated[Optional[str], typer.Option(
        "--expand", "-e", help="OData $expand")] = None,
    top: Annotated[Optional[int], typer.Option(
        "--top", "-n", help="Maximum results")] = None,
    skip: Annotated[Optional[int], typer.Option(
        "--skip", help="Skip N results")] = None,
    count: Annotated[Optional[bool], typer.Option(
        "--count/--no-count", help="Request count")] = None,
    orderby: Annotated[Optional[str], typer.Option(
        "--orderby", help="OData $orderby")] = None,
    result_format: Annotated[Optional[str], typer.Option(
        "--result-format", help="OData $resultFormat (e.g. GeoJSON, CSV, DataArray)")] = None,
    output: Annotated[Optional[Path], typer.Option(
        "--output", "-o", help="Write results to file (csv or json)")] = None,
    fmt: Annotated[OutputFormat, typer.Option(
        "--format", help="Output file format")] = OutputFormat.json,
) -> None:
    """List Datastreams."""
    cli_ctx = get_cli_context(ctx)
    params = make_query_params(
        filter, select, expand, top, skip, count, orderby, result_format)
    try:
        entities = cli_ctx.client.list(ENTITY_SET, params)
    except STAClientError as exc:
        print_error(str(exc))
        raise typer.Exit(1)
    if output:
        write_output(entities, output, fmt)
        print_success(f"Wrote {len(entities)} {ENTITY_SET} to {output}")
    else:
        print_entity_table(entities, ENTITY_SET)


@datastreams_app.command("get")
def get_datastream(
    ctx: typer.Context,
    entity_id: Annotated[str, typer.Argument(help="Datastream @iot.id")],
    expand: Annotated[Optional[str], typer.Option(
        "--expand", "-e", help="OData $expand")] = None,
) -> None:
    """Get a single Datastream by ID."""
    cli_ctx = get_cli_context(ctx)
    params = {"$expand": expand} if expand else None
    try:
        entity = cli_ctx.client.get(ENTITY_SET, entity_id, params)
    except STAClientError as exc:
        print_error(str(exc))
        raise typer.Exit(1)
    print_entity(entity, title=f"Datastream ({entity_id})")


@datastreams_app.command("create")
def create_datastream(
    ctx: typer.Context,
    data: Annotated[Optional[str], typer.Option(
        "--data", "-d", help="JSON payload string")] = None,
    file: Annotated[Optional[Path], typer.Option(
        "--file", "-F", help="Path to JSON file")] = None,
) -> None:
    """Create a new Datastream."""
    cli_ctx = get_cli_context(ctx)
    try:
        payload = load_payload(data, file)
        entity = cli_ctx.client.create(ENTITY_SET, payload)
    except (typer.BadParameter, STAClientError) as exc:
        print_error(str(exc))
        raise typer.Exit(1)
    print_success(f"Datastream created (id={entity.get('@iot.id', '?')})")
    print_entity(entity, title="Created Datastream")


@datastreams_app.command("patch")
def patch_datastream(
    ctx: typer.Context,
    entity_id: Annotated[str, typer.Argument(help="Datastream @iot.id")],
    data: Annotated[Optional[str], typer.Option(
        "--data", "-d", help="JSON payload string")] = None,
    file: Annotated[Optional[Path], typer.Option(
        "--file", "-F", help="Path to JSON file")] = None,
) -> None:
    """Patch (partial update) a Datastream by ID."""
    cli_ctx = get_cli_context(ctx)
    try:
        payload = load_payload(data, file)
        cli_ctx.client.patch(ENTITY_SET, entity_id, payload)
    except (typer.BadParameter, STAClientError) as exc:
        print_error(str(exc))
        raise typer.Exit(1)
    print_success(f"Datastream {entity_id} updated.")
    entity = cli_ctx.client.get(ENTITY_SET, entity_id)
    print_entity(entity, title=f"Datastream ({entity_id})")


@datastreams_app.command("delete")
def delete_datastream(
    ctx: typer.Context,
    entity_id: Annotated[str, typer.Argument(help="Datastream @iot.id")],
    yes: Annotated[bool, typer.Option(
        "--yes", "-y", help="Skip confirmation prompt")] = False,
) -> None:
    """Delete a Datastream by ID."""
    if not yes:
        typer.confirm(f"Delete Datastream {entity_id}?", abort=True)
    cli_ctx = get_cli_context(ctx)
    try:
        cli_ctx.client.delete(ENTITY_SET, entity_id)
    except STAClientError as exc:
        print_error(str(exc))
        raise typer.Exit(1)
    print_success(f"Datastream {entity_id} deleted.")
