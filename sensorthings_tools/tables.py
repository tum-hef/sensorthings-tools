"""Reading observations from Excel and CSV tables."""

from __future__ import annotations

import csv
import math
import re
from collections.abc import Iterator
from datetime import date, datetime, time, timezone, tzinfo
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.utils.exceptions import InvalidFileException

EXCEL_SUFFIXES = {".xlsx", ".xlsm"}
TEXT_SUFFIXES = {".csv", ".tsv", ".txt"}

_EMPTY = {"", "nan", "na", "n/a", "#n/a", "null"}
_INTEGER = re.compile(r"[+-]?\d+")
_NUMBER = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?")
_COMMA_NUMBER = re.compile(r"[+-]?\d+(,\d+)+")


class TableError(ValueError):
    """A table, or a value in it, cannot be used."""


# ── Files ─────────────────────────────────────────────────────────────────────


class Table:
    """The header and rows of a table. Rows are numbered as in the file, from 1."""

    def __init__(self, headers: list[str], rows: Iterator[tuple[int, list[Any]]]) -> None:
        self.headers = headers
        self.rows = rows

    def column(self, name: str) -> int:
        """Return the position of the column called *name*."""
        count = self.headers.count(name.strip())
        if count == 1:
            return self.headers.index(name.strip())
        if count > 1:
            raise TableError(f"There are {count} columns called '{name}'.")
        available = ", ".join(f"'{h}'" for h in self.headers if h)
        raise TableError(f"There is no column '{name}'. The columns are: {available}.")


def read_table(
    path: Path,
    *,
    sheet: str | None = None,
    header_row: int = 1,
    delimiter: str | None = None,
    encoding: str = "utf-8-sig",
) -> Table:
    """Open an Excel or CSV file. Excel files use the first sheet by default."""
    suffix = path.suffix.lower()
    try:
        if suffix in EXCEL_SUFFIXES:
            records = _excel_records(path, sheet)
        elif suffix in TEXT_SUFFIXES:
            if sheet is not None:
                raise TableError("Only Excel files have sheets.")
            records = _csv_records(path, header_row, delimiter, encoding)
        else:
            supported = ", ".join(sorted(EXCEL_SUFFIXES | TEXT_SUFFIXES))
            raise TableError(f"Cannot read '{suffix}' files. Use one of: {supported}.")
    except OSError as exc:
        raise TableError(f"Cannot read file: {exc}") from exc

    rows = enumerate(records, start=1)
    for number, record in rows:
        if number == header_row:
            return Table([_text(cell) for cell in record], rows)
    raise TableError(f"The table has no row {header_row} to use as header.")


def _excel_records(path: Path, sheet: str | None) -> Iterator[list[Any]]:
    try:
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except (InvalidFileException, KeyError, ValueError, OSError) as exc:
        raise TableError(f"Cannot read '{path}' as an Excel file: {exc}") from exc
    except Exception as exc:  # zipfile.BadZipFile, XML errors
        raise TableError(f"Cannot read '{path}' as an Excel file: {exc}") from exc
    names = [ws.title for ws in workbook.worksheets]
    if sheet is not None and sheet not in names:
        raise TableError(f"There is no sheet '{sheet}'. The sheets are: {', '.join(names)}.")
    worksheet = workbook[sheet or names[0]]
    # Some programs write a wrong size into the file, which would cut off rows.
    worksheet.reset_dimensions()
    return (list(row) for row in worksheet.iter_rows(values_only=True))


def _csv_records(
    path: Path, header_row: int, delimiter: str | None, encoding: str
) -> Iterator[list[Any]]:
    try:
        text = path.read_text(encoding=encoding)
    except UnicodeDecodeError as exc:
        raise TableError(
            f"The file is not encoded as {encoding}. Try --encoding cp1252.") from exc
    except LookupError as exc:
        raise TableError(f"Unknown encoding '{encoding}'.") from exc
    lines = text.splitlines(keepends=True)
    if delimiter is None:
        header = lines[header_row - 1] if len(lines) >= header_row else ""
        delimiter = max(",;\t|", key=header.count)
    return csv.reader(lines, delimiter=delimiter)


# ── Values ────────────────────────────────────────────────────────────────────


def _text(cell: Any) -> str:
    return "" if cell is None else str(cell).strip()


def is_empty(cell: Any) -> bool:
    """Whether a cell holds no value. Includes common markers such as NaN."""
    if isinstance(cell, float):
        return math.isnan(cell)
    return _text(cell).lower() in _EMPTY


def parse_id(cell: Any) -> str:
    """Return an entity id as text, undoing Excel's habit of storing 5 as 5.0."""
    if isinstance(cell, float) and cell.is_integer():
        return str(int(cell))
    return _text(cell)


def parse_timestamp(
    cells: list[Any], tz: tzinfo | None = None, time_format: str | None = None
) -> tuple[str, bool]:
    """Convert the cells holding a timestamp to ISO 8601 in UTC.

    Several cells, such as a date and a time, are joined. *tz* applies to times
    that carry no time zone themselves. The second return value is True when the
    time occurred twice because the clocks went back; the first is then used.
    """
    native = all(isinstance(c, (date, time)) for c in cells)
    if len(cells) == 1 and isinstance(cells[0], datetime):
        moment = cells[0]
    else:
        text = " ".join(
            _text(c.date() if isinstance(c, datetime) and len(cells) > 1 else c)
            for c in cells)
        moment = _parse_time_text(text, None if native else time_format)

    ambiguous = False
    if moment.tzinfo is None:
        if tz is None:
            raise TableError(
                f"'{moment}' has no time zone. Pass --timezone, "
                "for example Europe/Berlin or UTC.")
        local = moment.replace(tzinfo=tz, fold=0)
        if local.astimezone(timezone.utc).astimezone(tz).replace(tzinfo=None) != moment:
            raise TableError(
                f"'{moment}' does not exist in {tz}, because the clocks went forward. "
                "If the logger ignores summer time, pass a fixed zone such as "
                "Etc/GMT-1 (which means UTC+1).")
        ambiguous = local.utcoffset() != local.replace(fold=1).utcoffset()
        moment = local
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"), ambiguous


def _parse_time_text(text: str, time_format: str | None) -> datetime:
    if time_format:
        try:
            return datetime.strptime(text, time_format)
        except ValueError as exc:
            raise TableError(f"'{text}' does not match the format '{time_format}'.") from exc
    # Without this, some Unix timestamps would be taken for dates around 1700.
    if not re.fullmatch(r"[\d.]+", text):
        try:
            return datetime.fromisoformat(text)
        except ValueError:
            pass
    raise TableError(
        f"Cannot read '{text}' as a time. Pass --time-format, "
        "for example '%d.%m.%Y %H:%M'.")


def parse_result(cell: Any, observation_type: str = "", decimal: str = ".") -> Any:
    """Convert a cell to an observation result fitting the Datastream's type."""
    kind = observation_type.rsplit("/", 1)[-1]
    if isinstance(cell, (date, time)):
        raise TableError(f"'{cell}' is a date or time, not a result.")

    if kind == "OM_TruthObservation":
        truth = {"true": True, "1": True, "false": False, "0": False}.get(_text(cell).lower())
        if truth is None:
            raise TableError(f"'{cell}' is not true or false.")
        return truth
    if kind == "OM_CategoryObservation":
        return _text(cell)

    numeric = kind in ("OM_Measurement", "OM_CountObservation")
    number = _parse_number(cell, decimal)
    if number is None:
        if numeric or _COMMA_NUMBER.fullmatch(_text(cell)):
            hint = " Pass --decimal , if the comma is a decimal point." if "," in _text(cell) else ""
            raise TableError(f"'{cell}' is not a number.{hint}")
        return cell if isinstance(cell, bool) else _text(cell)
    if kind == "OM_CountObservation":
        if number != int(number):
            raise TableError(f"'{cell}' is not a whole number.")
        return int(number)
    return number


def _parse_number(cell: Any, decimal: str) -> int | float | None:
    if isinstance(cell, bool):
        return None
    if isinstance(cell, (int, float)):
        return cell if math.isfinite(cell) else None
    text = _text(cell)
    if decimal == ",":
        if "." in text:
            return None
        text = text.replace(",", ".")
    if _INTEGER.fullmatch(text):
        return int(text)
    if _NUMBER.fullmatch(text) and math.isfinite(float(text)):
        return float(text)
    return None
