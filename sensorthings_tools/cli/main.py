from __future__ import annotations

from typing import Annotated, Optional

import typer
from rich.console import Console

from sensorthings_tools.cli.batch import run_batch
from sensorthings_tools.cli.context import build_context
from sensorthings_tools.cli.datastreams import datastreams_app
from sensorthings_tools.cli.locations import locations_app
from sensorthings_tools.cli.observations import observations_app
from sensorthings_tools.cli.observed_properties import observed_properties_app
from sensorthings_tools.cli.output import print_entity, print_error
from sensorthings_tools.cli.sensors import sensors_app
from sensorthings_tools.cli.things import things_app
from sensorthings_tools.client.exceptions import STAClientError

app = typer.Typer(
    name="sensorthings-tools",
    help="OGC SensorThings API CLI client.",
    no_args_is_help=True,
)

app.add_typer(things_app)
app.add_typer(locations_app)
app.add_typer(datastreams_app)
app.add_typer(sensors_app)
app.add_typer(observed_properties_app)
app.add_typer(observations_app)
app.command("batch")(run_batch)

console = Console()


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    url: Annotated[Optional[str], typer.Option("--url", "-u", help="STA base URL", envvar="STA_BASE_URL")] = None,
    auth_type: Annotated[Optional[str], typer.Option("--auth-type", help="Authentication type: none|basic|keycloak")] = None,
    username: Annotated[Optional[str], typer.Option("--username", help="Username for basic/keycloak auth")] = None,
    password: Annotated[Optional[str], typer.Option("--password", help="Password for basic/keycloak auth")] = None,
    keycloak_url: Annotated[Optional[str], typer.Option("--keycloak-url", help="Keycloak base URL")] = None,
    realm: Annotated[Optional[str], typer.Option("--realm", help="Keycloak realm")] = None,
    client_id: Annotated[Optional[str], typer.Option("--client-id", help="Keycloak client ID")] = None,
    client_secret: Annotated[Optional[str], typer.Option("--client-secret", help="Keycloak client secret")] = None,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Enable verbose logging")] = False,
) -> None:
    """SensorThings API client.

    Global options are available to all subcommands. Set defaults via environment
    variables or a .env file in the working directory.
    """
    cli_ctx = build_context(
        base_url=url,
        auth_type=auth_type,
        username=username,
        password=password,
        keycloak_url=keycloak_url,
        realm=realm,
        client_id=client_id,
        client_secret=client_secret,
        verbose=verbose or None,
    )
    ctx.ensure_object(dict)
    ctx.obj = cli_ctx

    # When no subcommand is given but --url is provided, show the API root.
    if ctx.invoked_subcommand is None and url:
        try:
            root = cli_ctx.client.get_root()
        except STAClientError as exc:
            print_error(str(exc))
            raise typer.Exit(1)
        print_entity(root, title=f"API Root — {cli_ctx.settings.sta_base_url}")
