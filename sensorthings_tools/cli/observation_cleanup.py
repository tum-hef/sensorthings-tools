"""Commands that delete many Observations at once."""

from __future__ import annotations

import enum
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Annotated, Any, Optional

import requests
import typer
from rich.markup import escape
from rich.progress import track
from rich.table import Table

from sensorthings_tools.cli._shared import (
    entity_key, fail, fetch_datastreams, get_cli_context, load_timezone)
from sensorthings_tools.cli.context import CLIContext
from sensorthings_tools.cli.output import console, print_error, print_success, print_warning
from sensorthings_tools.client.base import STAClient
from sensorthings_tools.client.batch import Batch
from sensorthings_tools.client.exceptions import STAClientError
from sensorthings_tools.models.query_params import QueryParams
from sensorthings_tools.tables import TableError, parse_timestamp

PAGE_SIZE = 10_000
BATCH_SIZE = 1000

Observation = dict[str, Any]

DatastreamOption = Annotated[Optional[list[str]], typer.Option(
    "--datastream", help="Only this Datastream ID. Repeat it for several. Default: all Datastreams")]
DryRunOption = Annotated[bool, typer.Option(
    "--dry-run", help="Show what would be deleted, without deleting")]
YesOption = Annotated[bool, typer.Option(
    "--yes", "-y", help="Skip confirmation prompt")]


class Keep(str, enum.Enum):
    """Which of several duplicates to keep."""

    first = "first"
    last = "last"


@dataclass
class Selection:
    """The Observations to delete from one Datastream."""

    datastream: str
    name: str
    observations: list[Observation]


# ── Commands ──────────────────────────────────────────────────────────────────


def deduplicate_observations(
    ctx: typer.Context,
    datastream: DatastreamOption = None,
    keep: Annotated[Keep, typer.Option(
        "--keep", help="Which duplicate to keep: the first or the last one added")] = Keep.first,
    dry_run: DryRunOption = False,
    yes: YesOption = False,
) -> None:
    """Delete Observations with the same phenomenonTime as another in their Datastream.

    One Observation is kept for each phenomenonTime.
    """
    different = 0

    def pick(observations: list[Observation]) -> list[Observation]:
        nonlocal different
        duplicates, changed = find_duplicates(observations, keep)
        different += changed
        return duplicates

    cli_ctx = get_cli_context(ctx)
    selections = _select(cli_ctx.client, datastream, pick=pick)
    warnings = []
    if different:
        warnings.append(
            f"{different} of these have a different result than the Observation that is kept.")
    _confirm_and_delete(cli_ctx, selections, datastream, "duplicate Observations", warnings, dry_run, yes)


def delete_all_observations(
    ctx: typer.Context,
    datastream: DatastreamOption = None,
    dry_run: DryRunOption = False,
    yes: YesOption = False,
) -> None:
    """Delete all Observations, of all Datastreams or only the given ones."""
    cli_ctx = get_cli_context(ctx)
    selections = _select(cli_ctx.client, datastream)
    _confirm_and_delete(cli_ctx, selections, datastream, "Observations", [], dry_run, yes)


def delete_observation_period(
    ctx: typer.Context,
    start: Annotated[Optional[str], typer.Option(
        "--from", help="Start of the period, e.g. 2024-01-31 or 2024-01-31T14:00. Default: no limit")] = None,
    end: Annotated[Optional[str], typer.Option(
        "--to", help="End of the period. A date includes that whole day. Default: no limit")] = None,
    tz_name: Annotated[Optional[str], typer.Option(
        "--timezone", help="Time zone of --from and --to, e.g. Europe/Berlin or UTC")] = None,
    datastream: DatastreamOption = None,
    dry_run: DryRunOption = False,
    yes: YesOption = False,
) -> None:
    """Delete Observations whose phenomenonTime lies within a period.

    The period includes both its start and its end.
    """
    if start is None and end is None:
        fail("Provide --from, --to or both. To delete everything, use delete-all.")
    tz = load_timezone(tz_name)
    try:
        since = _parse_limit(start, tz)[0] if start is not None else None
        until, exclusive = _parse_limit(end, tz, is_end=True) if end is not None else (None, False)
    except TableError as exc:
        fail(str(exc))
    if since and until and (_as_datetime(since) > _as_datetime(until)):
        fail("--from is later than --to.")

    conditions = []
    if since:
        conditions.append(f"phenomenonTime ge {since}")
    if until:
        conditions.append(f"phenomenonTime {'lt' if exclusive else 'le'} {until}")
    console.print(
        f"Period (UTC): {since or 'no start'} to {until or 'no end'}"
        + (" (not included)" if exclusive else ""))

    cli_ctx = get_cli_context(ctx)
    selections = _select(
        cli_ctx.client, datastream, filter=" and ".join(conditions))
    _confirm_and_delete(cli_ctx, selections, datastream, "Observations", [], dry_run, yes)


# ── Choosing what to delete ───────────────────────────────────────────────────


def find_duplicates(
    observations: list[Observation], keep: Keep = Keep.first
) -> tuple[list[Observation], int]:
    """Return the Observations to delete so that each phenomenonTime occurs once.

    The second value counts those whose result differs from the one kept.
    """
    if all(isinstance(o["@iot.id"], int) for o in observations):
        observations = sorted(observations, key=lambda o: o["@iot.id"])
    groups: dict[str, list[Observation]] = {}
    for observation in observations:
        when = observation.get("phenomenonTime")
        if when:
            groups.setdefault(when, []).append(observation)

    duplicates: list[Observation] = []
    different = 0
    for group in groups.values():
        kept = group[0] if keep is Keep.first else group[-1]
        for observation in group:
            if observation is not kept:
                duplicates.append(observation)
                different += observation.get("result") != kept.get("result")
    return duplicates, different


def _select(
    client: STAClient,
    datastream: list[str] | None,
    filter: str | None = None,
    pick: Callable[[list[Observation]], list[Observation]] | None = None,
) -> list[Selection]:
    """Find the Observations to delete, per Datastream. No *datastream* means all."""
    params = QueryParams(
        filter=filter, select="id,phenomenonTime,result", orderby="id asc")
    try:
        names = _datastream_names(client, datastream)
        selections = []
        for stream, name in track(
                names.items(), description="Searching", console=console, transient=True):
            found = client.list(
                f"Datastreams({entity_key(stream)})/Observations", params, page_size=PAGE_SIZE)
            # If entities are added meanwhile, one can show up on two pages. It
            # must not be taken for its own duplicate.
            unique = list({o["@iot.id"]: o for o in found}.values())
            selections.append(Selection(stream, name, pick(unique) if pick else unique))
    except (STAClientError, requests.RequestException) as exc:
        fail(f"{exc}\nNothing was deleted.")
    return [s for s in selections if s.observations]


def _datastream_names(client: STAClient, ids: list[str] | None) -> dict[str, str]:
    if ids:
        ids = list(dict.fromkeys(i.strip() for i in ids))
        streams = fetch_datastreams(client, ids)
        missing = [i for i in ids if i not in streams]
        if missing:
            raise STAClientError(f"There is no Datastream {', '.join(missing)}.")
        return {i: str(streams[i].get("name", "")) for i in ids}
    return {
        str(s["@iot.id"]): str(s.get("name", ""))
        for s in client.list("Datastreams", QueryParams(select="id,name", orderby="id asc"))
    }


def _parse_limit(text: str, tz: Any, is_end: bool = False) -> tuple[str, bool]:
    """Return a limit of the period in UTC, and whether it is itself excluded."""
    text = text.strip()
    try:
        moment, whole_day = datetime.combine(date.fromisoformat(text), time()), True
    except ValueError:
        try:
            moment, whole_day = datetime.fromisoformat(text), False
        except ValueError as exc:
            raise TableError(
                f"Cannot read '{text}' as a time. "
                "Write it like 2024-01-31 or 2024-01-31T14:00.") from exc
    exclusive = is_end and whole_day
    if exclusive:
        moment += timedelta(days=1)
    when, ambiguous = parse_timestamp([moment], tz)
    if ambiguous:
        print_warning(
            f"{text} occurred twice, because the clocks went back. It is taken as summer time.")
    return when, exclusive


def _as_datetime(when: str) -> datetime:
    return datetime.fromisoformat(when)


# ── Deleting ──────────────────────────────────────────────────────────────────


def _confirm_and_delete(
    cli_ctx: CLIContext,
    selections: list[Selection],
    datastream: list[str] | None,
    what: str,
    warnings: list[str],
    dry_run: bool,
    yes: bool,
) -> None:
    total = sum(len(s.observations) for s in selections)
    if not total:
        print_success(f"There are no {what} to delete.")
        return

    table = Table(title=f"{total} {what} to delete")
    for header in ("Datastream", "Name", "To delete", "First (UTC)", "Last (UTC)"):
        table.add_column(header, overflow="fold")
    for selection in selections:
        times = [o.get("phenomenonTime") or "" for o in selection.observations]
        table.add_row(
            escape(selection.datastream), escape(selection.name),
            str(len(times)), min(times), max(times))
    console.print(table)
    for warning in warnings:
        print_warning(warning)
    if dry_run:
        print_success("Nothing was deleted.")
        return

    scope = "the given Datastreams" if datastream else "[bold]all Datastreams[/bold]"
    print_warning(
        f"This permanently deletes {total} {what} from {scope} on "
        f"{escape(cli_ctx.settings.sta_base_url)}. It cannot be undone.")
    if not yes:
        typer.confirm("Continue?", abort=True)

    ids = [str(o["@iot.id"]) for s in selections for o in s.observations]
    _delete(cli_ctx.client, ids)


def _delete(client: STAClient, ids: list[str]) -> None:
    deleted = failed = 0
    error: str | None = None
    chunks = [ids[i:i + BATCH_SIZE] for i in range(0, len(ids), BATCH_SIZE)]
    for chunk in track(chunks, description="Deleting", console=console, transient=True):
        batch = Batch()
        for number, observation in enumerate(chunk):
            batch.delete("Observations", entity_key(observation), id=f"d{number}")
        try:
            results = client.batch(batch)
        except STAClientError as exc:
            print_error(escape(str(exc)))
            print_warning(
                f"Stopped after deleting {deleted} of {len(ids)} Observations. "
                "Run the command again to delete the rest.")
            raise typer.Exit(1)
        # 404 means that someone else deleted it in the meantime.
        refused = [r for r in results if not r.ok and r.status != 404]
        deleted += len(results) - len(refused)
        failed += len(refused)
        if refused and error is None:
            error = f"{refused[0].request.url}: {refused[0].error}"
        if len(refused) == len(chunk):
            break
    if error:
        print_error(escape(error))
        print_warning(
            f"Deleted {deleted} of {len(ids)} Observations, {failed} were refused. "
            "Run the command again to retry the rest.")
        raise typer.Exit(1)
    print_success(f"Deleted {deleted} Observations.")
