from __future__ import annotations

from pathlib import Path
from typing import Annotated, Optional

import typer

from sensorthings_tools.cli._shared import get_cli_context, load_payload, make_query_params
from sensorthings_tools.cli.observation_cleanup import (
    deduplicate_observations, delete_all_observations, delete_observation_period)
from sensorthings_tools.cli.observation_import import import_observations
from sensorthings_tools.cli.output import OutputFormat, print_entity, print_entity_table, print_error, print_success, write_output
from sensorthings_tools.client.entity_sets import EntitySet
from sensorthings_tools.client.exceptions import STAClientError

ENTITY_SET = EntitySet.OBSERVATIONS.value

observations_app = typer.Typer(
    name="observation", help="Manage Observation entities.")
observations_app.command("import")(import_observations)
observations_app.command("deduplicate")(deduplicate_observations)
observations_app.command("delete-period")(delete_observation_period)
observations_app.command("delete-all")(delete_all_observations)


@observations_app.command("list")
def list_observations(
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
    """List Observations."""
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


@observations_app.command("get")
def get_observation(
    ctx: typer.Context,
    entity_id: Annotated[str, typer.Argument(help="Observation @iot.id")],
    expand: Annotated[Optional[str], typer.Option(
        "--expand", "-e", help="OData $expand")] = None,
) -> None:
    """Get a single Observation by ID."""
    cli_ctx = get_cli_context(ctx)
    params = {"$expand": expand} if expand else None
    try:
        entity = cli_ctx.client.get(ENTITY_SET, entity_id, params)
    except STAClientError as exc:
        print_error(str(exc))
        raise typer.Exit(1)
    print_entity(entity, title=f"Observation ({entity_id})")


@observations_app.command("create")
def create_observation(
    ctx: typer.Context,
    data: Annotated[Optional[str], typer.Option(
        "--data", "-d", help="JSON payload string")] = None,
    file: Annotated[Optional[Path], typer.Option(
        "--file", "-F", help="Path to JSON file")] = None,
) -> None:
    """Create a new Observation."""
    cli_ctx = get_cli_context(ctx)
    try:
        payload = load_payload(data, file)
        entity = cli_ctx.client.create(ENTITY_SET, payload)
    except (typer.BadParameter, STAClientError) as exc:
        print_error(str(exc))
        raise typer.Exit(1)
    print_success(f"Observation created (id={entity.get('@iot.id', '?')})")
    print_entity(entity, title="Created Observation")


@observations_app.command("patch")
def patch_observation(
    ctx: typer.Context,
    entity_id: Annotated[str, typer.Argument(help="Observation @iot.id")],
    data: Annotated[Optional[str], typer.Option(
        "--data", "-d", help="JSON payload string")] = None,
    file: Annotated[Optional[Path], typer.Option(
        "--file", "-F", help="Path to JSON file")] = None,
) -> None:
    """Patch (partial update) an Observation by ID."""
    cli_ctx = get_cli_context(ctx)
    try:
        payload = load_payload(data, file)
        cli_ctx.client.patch(ENTITY_SET, entity_id, payload)
    except (typer.BadParameter, STAClientError) as exc:
        print_error(str(exc))
        raise typer.Exit(1)
    print_success(f"Observation {entity_id} updated.")
    entity = cli_ctx.client.get(ENTITY_SET, entity_id)
    print_entity(entity, title=f"Observation ({entity_id})")


@observations_app.command("delete")
def delete_observation(
    ctx: typer.Context,
    entity_id: Annotated[str, typer.Argument(help="Observation @iot.id")],
    yes: Annotated[bool, typer.Option(
        "--yes", "-y", help="Skip confirmation prompt")] = False,
) -> None:
    """Delete an Observation by ID."""
    if not yes:
        typer.confirm(f"Delete Observation {entity_id}?", abort=True)
    cli_ctx = get_cli_context(ctx)
    try:
        cli_ctx.client.delete(ENTITY_SET, entity_id)
    except STAClientError as exc:
        print_error(str(exc))
        raise typer.Exit(1)
    print_success(f"Observation {entity_id} deleted.")
