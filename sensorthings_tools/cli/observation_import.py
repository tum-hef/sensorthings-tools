from __future__ import annotations

import enum
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Any, Optional
from zoneinfo import ZoneInfo

import typer
from rich.markup import escape
from rich.progress import track
from rich.table import Table as RichTable

from sensorthings_tools.cli._shared import get_cli_context
from sensorthings_tools.cli.output import console, print_error, print_success, print_warning
from sensorthings_tools.client.base import STAClient
from sensorthings_tools.client.batch import Batch
from sensorthings_tools.client.exceptions import STAClientError
from sensorthings_tools.tables import (
    Table, TableError, is_empty, parse_id, parse_result, parse_timestamp, read_table)

MAX_ERRORS_SHOWN = 10


class Decimal(str, enum.Enum):
    """Decimal separator."""

    point = "."
    comma = ","


@dataclass
class Row:
    """One observation read from the table."""

    number: int
    datastream: str
    payload: dict[str, Any]


def import_observations(
    ctx: typer.Context,
    file: Annotated[Path, typer.Option(
        "--file", "-F", help="Excel (.xlsx) or CSV file")],
    phenomenon_time_column: Annotated[list[str], typer.Option(
        "--phenomenon-time-column", help="Column with the phenomenonTime. Repeat it if date and time are in separate columns")],
    value_column: Annotated[str, typer.Option(
        "--value-column", help="Column with the observed values")],
    datastream: Annotated[Optional[str], typer.Option(
        "--datastream", help="Datastream ID, if the whole table belongs to one Datastream")] = None,
    datastream_column: Annotated[Optional[str], typer.Option(
        "--datastream-column", help="Column with Datastream IDs, if the table covers several")] = None,
    result_time_column: Annotated[Optional[str], typer.Option(
        "--result-time-column", help="Column with the resultTime. Default: the time of the import")] = None,
    tz_name: Annotated[Optional[str], typer.Option(
        "--timezone", help="Time zone of times that don't state one, e.g. Europe/Berlin or UTC")] = None,
    time_format: Annotated[Optional[str], typer.Option(
        "--time-format", help="Format of times written as text, e.g. '%d.%m.%Y %H:%M'. Default: ISO 8601")] = None,
    decimal: Annotated[Decimal, typer.Option(
        "--decimal", help="Decimal separator of numbers written as text")] = Decimal.point,
    sheet: Annotated[Optional[str], typer.Option(
        "--sheet", help="Excel sheet. Default: the first")] = None,
    delimiter: Annotated[Optional[str], typer.Option(
        "--delimiter", help="CSV column separator. Default: detected")] = None,
    encoding: Annotated[str, typer.Option(
        "--encoding", help="CSV text encoding")] = "utf-8-sig",
    header_row: Annotated[int, typer.Option(
        "--header-row", min=1, help="Row with the column names")] = 1,
    start_row: Annotated[int, typer.Option(
        "--start-row", min=1, help="Ignore data above this row, to continue an interrupted import")] = 1,
    batch_size: Annotated[int, typer.Option(
        "--batch-size", min=1, help="Observations to send per request")] = 1000,
    dry_run: Annotated[bool, typer.Option(
        "--dry-run", help="Check the table and show what would be imported")] = False,
) -> None:
    """Import Observations from an Excel or CSV table.

    The whole table is checked before anything is sent.
    """
    client = get_cli_context(ctx).client
    if (datastream is None) == (datastream_column is None):
        _fail("Provide either --datastream or --datastream-column.")
    try:
        tz = ZoneInfo(tz_name) if tz_name else None
    except (KeyError, ValueError, OSError):
        _fail(f"Unknown time zone '{tz_name}'.")
    if delimiter is not None:
        delimiter = delimiter.replace("\\t", "\t")
        if len(delimiter) != 1:
            _fail("--delimiter must be a single character.")

    import_time = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    errors: list[str] = []
    rows: list[Row] = []
    ambiguous = skipped = 0
    try:
        table = read_table(file, sheet=sheet, header_row=header_row,
                           delimiter=delimiter, encoding=encoding)
        time_at = [table.column(name) for name in phenomenon_time_column]
        value_at = table.column(value_column)
        stream_at = table.column(datastream_column) if datastream_column else None
        result_time_at = table.column(result_time_column) if result_time_column else None

        records = [(n, _padded(r, table)) for n, r in table.rows if n >= start_row]
        # Rows without a value are gaps in the data, which is normal.
        kept = [(n, r) for n, r in records if not is_empty(r[value_at])]
        skipped = sum(any(not is_empty(c) for c in r) for _, r in records) - len(kept)

        ids: dict[int, str] = {}
        for number, record in kept:
            stream = datastream if stream_at is None else parse_id(record[stream_at])
            ids[number] = (stream or "").strip()
        streams = _fetch_datastreams(client, sorted(set(ids.values()) - {""}))

        for number, record in kept:
            stream = ids[number]
            if stream not in streams:
                errors.append(f"Row {number}: there is no Datastream {stream}." if stream
                              else f"Row {number}: the Datastream ID is missing.")
                continue
            try:
                when, twice = parse_timestamp([record[i] for i in time_at], tz, time_format)
                ambiguous += twice
                payload = {
                    "phenomenonTime": when,
                    "resultTime": import_time,
                    "result": parse_result(
                        record[value_at], streams[stream].get("observationType") or "", decimal.value),
                }
                if result_time_at is not None and not is_empty(record[result_time_at]):
                    payload["resultTime"], _ = parse_timestamp(
                        [record[result_time_at]], tz, time_format)
            except (TableError, OverflowError) as exc:
                errors.append(f"Row {number}: {exc}")
                continue
            rows.append(Row(number, stream, payload))
    except (TableError, STAClientError) as exc:
        _fail(str(exc))

    if errors:
        for error in errors[:MAX_ERRORS_SHOWN]:
            print_error(escape(error))
        if len(errors) > MAX_ERRORS_SHOWN:
            print_error(f"... and {len(errors) - MAX_ERRORS_SHOWN} more.")
        _fail("Nothing was imported.")
    if not rows:
        _fail("The table contains no observations.")

    _print_summary(rows, streams)
    at_import = sum(r.payload["resultTime"] == import_time for r in rows)
    if at_import:
        console.print(f"{at_import} observations get the time of this import as resultTime: {import_time}")
    if skipped:
        print_warning(f"{skipped} rows have no value and are left out.")
    if ambiguous:
        print_warning(
            f"{ambiguous} times occurred twice, because the clocks went back. "
            "They are taken as summer time.")
    if dry_run:
        print_success(f"{len(rows)} observations are ready to import. Nothing was sent.")
        return
    _send(client, rows, batch_size)


def _send(client: STAClient, rows: list[Row], batch_size: int) -> None:
    chunks = [rows[i:i + batch_size] for i in range(0, len(rows), batch_size)]
    done = 0
    for chunk in track(chunks, description="Importing", console=console, transient=True):
        batch = Batch()
        for row in chunk:
            # One group per request, so that a failure leaves no partial request.
            batch.create(f"Datastreams({_key(row.datastream)})/Observations", row.payload,
                         id=f"row{row.number}", group="import")
        first, last = chunk[0].number, chunk[-1].number
        try:
            results = client.batch(batch)
        except STAClientError as exc:
            print_error(f"Rows {first} to {last}: {escape(str(exc))}")
            print_warning(
                f"{done} observations were imported, from the rows above {first}. Check whether "
                f"these rows arrived before you continue with --start-row {first}.")
            raise typer.Exit(1)
        failed = next((r for r in results if not r.ok and not r.rolled_back), None)
        if failed is not None:
            number = failed.request.id.removeprefix("row")
            print_error(f"Row {number}: {escape(failed.error or '')}")
            if failed.status == 400 and not failed.body:
                print_warning("A common cause is that the Datastream's Thing has no Location.")
            print_warning(
                f"{done} observations were imported. Rows {first} and below were not. "
                f"Once fixed, continue with --start-row {first}.")
            raise typer.Exit(1)
        done += len(chunk)
    print_success(f"Imported {done} observations.")


def _fetch_datastreams(client: STAClient, ids: list[str]) -> dict[str, dict[str, Any]]:
    """Return the Datastreams that exist, by id."""
    if not ids:
        return {}
    batch = Batch()
    for stream in ids:
        batch.add("get", f"Datastreams({_key(stream)})?$select=id,name,observationType")
    found = {}
    for stream, result in zip(ids, client.batch(batch)):
        if result.ok and isinstance(result.body, dict):
            found[stream] = result.body
        elif result.status not in (400, 404):
            raise STAClientError(f"Cannot read Datastream {stream}: {result.error}")
    return found


def _key(entity_id: str) -> str:
    """Return *entity_id* as written in a URL: numbers plain, text in quotes."""
    if entity_id.isdecimal():
        return entity_id
    return "'" + entity_id.strip("'").replace("'", "''") + "'"


def _padded(record: list[Any], table: Table) -> list[Any]:
    """Fill up rows that are shorter than the header."""
    return record + [None] * (len(table.headers) - len(record))


def _print_summary(rows: list[Row], streams: dict[str, dict[str, Any]]) -> None:
    times: dict[str, list[str]] = {}
    for row in rows:
        times.setdefault(row.datastream, []).append(row.payload["phenomenonTime"])
    table = RichTable(title=f"{len(rows)} observations")
    for header in ("Datastream", "Name", "Observations", "First (UTC)", "Last (UTC)"):
        table.add_column(header, overflow="fold")
    for stream, when in times.items():
        table.add_row(escape(stream), escape(str(streams[stream].get("name", ""))),
                      str(len(when)), min(when), max(when))
    console.print(table)


def _fail(message: str) -> None:
    print_error(escape(message))
    raise typer.Exit(1)
