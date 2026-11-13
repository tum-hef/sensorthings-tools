"""Export all Observations from a SensorThings API service to Excel workbooks.

Output (in --out-dir, default ``data/``):

* ``<Thing name>.xlsx`` – one workbook per Thing, with
    - an ``Index`` sheet mapping sheet names to full Datastream names, and
    - one sheet per Datastream with columns: Timestamp, ObservedProperty, Value
* ``all_observations.xlsx`` – master workbook with columns:
    Thing, Datastream, ObservedProperty, Timestamp, Value
  Excel sheets are limited to 1,048,576 rows, so the master data is split
  across "All observations", "All observations (2)", ... as needed.

Timestamps are the Observation ``phenomenonTime`` converted to UTC (the start
instant is used for interval times). String results that look numeric are
converted to numbers.

Configuration is read from the project .env file or environment variables
(STA_BASE_URL, STA_AUTH_TYPE, ...).

Usage
-----
    python scripts/export_observations_to_excel.py [--out-dir data] [--page-size 10000]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import OrderedDict
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import requests
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from statools.auth.factory import create_auth  # noqa: E402
from statools.config import Settings  # noqa: E402

EXCEL_MAX_ROWS = 1_048_576
SHEET_NAME_MAX = 31
INVALID_SHEET_CHARS = re.compile(r"[\[\]:*?/\\]")
INVALID_FILE_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
ABBREVIATIONS = [
    ("temperature", "temp"),
    ("volumetric", "vol"),
    ("capacitive", "cap"),
]


# ── HTTP ──────────────────────────────────────────────────────────────────────


class Fetcher:
    """Minimal paginating GET helper.

    Some servers advertise ``@iot.nextLink`` URLs with a different service
    root than the one we connect to (e.g. a misconfigured ``serviceRootUrl``
    behind a proxy). We rewrite such links onto our configured base URL.
    """

    def __init__(self, base_url: str, session: requests.Session) -> None:
        self.base_url = base_url.rstrip("/")
        self.session = session
        self._base_path_tail = urlsplit(self.base_url).path.rstrip("/").rsplit("/", 1)[-1]

    def _rewrite(self, link: str) -> str:
        if link.startswith(self.base_url):
            return link
        # Find the version segment (e.g. "/v1.1/") and graft the remainder onto base_url.
        marker = f"/{self._base_path_tail}/"
        idx = link.find(marker)
        if idx == -1:
            return link
        return f"{self.base_url}/{link[idx + len(marker):]}"

    def paginate(self, path: str, params: dict[str, str]) -> Iterator[dict[str, Any]]:
        url: str | None = f"{self.base_url}/{path.lstrip('/')}"
        first = True
        while url:
            for attempt in range(5):
                try:
                    resp = self.session.get(url, params=params if first else None, timeout=120)
                    resp.raise_for_status()
                    break
                except requests.RequestException as exc:
                    if attempt == 4:
                        raise
                    wait = 2 ** attempt
                    print(f"    request failed ({exc}); retrying in {wait}s", file=sys.stderr)
                    time.sleep(wait)
            first = False
            data = resp.json()
            yield from data.get("value", [])
            nxt = data.get("@iot.nextLink")
            url = self._rewrite(nxt) if nxt else None


# ── Value conversion ──────────────────────────────────────────────────────────


def parse_time(value: str | None) -> datetime | str | None:
    """Convert an ISO 8601 instant (or interval start) to a naive UTC datetime."""
    if not value:
        return None
    start = value.split("/", 1)[0]
    try:
        dt = datetime.fromisoformat(start.replace("Z", "+00:00"))
    except ValueError:
        return value
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def convert_result(value: Any) -> Any:
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        try:
            num = float(value)
        except ValueError:
            return value
        return int(num) if num.is_integer() and re.fullmatch(r"[+-]?\d+", value.strip()) else num
    return json.dumps(value, ensure_ascii=False)


# ── Naming ────────────────────────────────────────────────────────────────────


def safe_filename(name: str) -> str:
    cleaned = INVALID_FILE_CHARS.sub("_", name).strip().rstrip(".")
    return cleaned or "unnamed"


def sheet_title(name: str, used: set[str]) -> str:
    """Return an Excel-valid, unique (case-insensitive) sheet title."""
    title = INVALID_SHEET_CHARS.sub("_", name).strip().strip("'") or "Sheet"
    if len(title) > SHEET_NAME_MAX:
        for long, short in ABBREVIATIONS:
            title = re.sub(long, short, title, flags=re.IGNORECASE)
    if len(title) > SHEET_NAME_MAX:
        # Keep head and tail so distinguishing suffixes (e.g. depths) survive.
        title = f"{title[:19]}~{title[-(SHEET_NAME_MAX - 20):]}"
    candidate, n = title, 2
    while candidate.lower() in used:
        suffix = f" ({n})"
        candidate = title[: SHEET_NAME_MAX - len(suffix)] + suffix
        n += 1
    used.add(candidate.lower())
    return candidate


def short_datastream_name(ds_name: str, thing_name: str) -> str:
    prefix = f"{thing_name} - "
    return ds_name[len(prefix):] if ds_name.startswith(prefix) else ds_name


# ── Sheet writer with row-limit rollover ──────────────────────────────────────


class RollingSheet:
    """Append rows to a write-only sheet, starting a new sheet at Excel's row limit."""

    def __init__(self, wb: Workbook, base_title: str, header: list[str],
                 widths: list[int], used: set[str]) -> None:
        self.wb, self.base_title, self.header, self.widths, self.used = wb, base_title, header, widths, used
        self.part = 0
        self.rows_in_sheet = 0
        self.titles: list[str] = []
        self._new_sheet()

    def _new_sheet(self) -> None:
        self.part += 1
        base = self.base_title if self.part == 1 else f"{self.base_title[:SHEET_NAME_MAX - 5]} ({self.part})"
        title = sheet_title(base, self.used)
        ws = self.wb.create_sheet(title=title)
        for i, w in enumerate(self.widths):
            ws.column_dimensions[chr(ord("A") + i)].width = w
        ws.freeze_panes = "A2"
        header = []
        for h in self.header:
            c = WriteOnlyCell(ws, value=h)
            c.font = Font(bold=True)
            header.append(c)
        ws.append(header)
        self.ws = ws
        self.rows_in_sheet = 1
        self.titles.append(title)

    def append(self, row: list[Any]) -> None:
        if self.rows_in_sheet >= EXCEL_MAX_ROWS:
            self._new_sheet()
        self.ws.append(row)
        self.rows_in_sheet += 1


# ── Main export ───────────────────────────────────────────────────────────────


def load_datastreams(fetcher: Fetcher) -> "OrderedDict[int, dict[str, Any]]":
    """Return {thing_id: {"name": ..., "datastreams": [...]}} ordered by Thing id."""
    things: dict[int, dict[str, Any]] = {}
    for t in fetcher.paginate("Things", {"$select": "id,name", "$orderby": "id", "$top": "1000"}):
        things[t["@iot.id"]] = {"name": t["name"], "datastreams": []}

    params = {
        "$select": "id,name,unitOfMeasurement",
        "$expand": "Thing($select=id),ObservedProperty($select=name)",
        "$orderby": "id",
        "$top": "1000",
    }
    for ds in fetcher.paginate("Datastreams", params):
        tid = ds["Thing"]["@iot.id"]
        things.setdefault(tid, {"name": f"Thing {tid}", "datastreams": []})
        things[tid]["datastreams"].append(ds)
    return OrderedDict(sorted(things.items()))


def observations(fetcher: Fetcher, ds_id: int, page_size: int) -> Iterator[tuple[Any, Any]]:
    params = {
        "$select": "phenomenonTime,result",
        "$orderby": "phenomenonTime asc,id asc",
        "$top": str(page_size),
    }
    for obs in fetcher.paginate(f"Datastreams({ds_id})/Observations", params):
        yield parse_time(obs.get("phenomenonTime")), convert_result(obs.get("result"))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", default=str(REPO_ROOT / "data"), help="Output folder (default: ./data)")
    ap.add_argument("--page-size", type=int, default=10000, help="Observations per request")
    ap.add_argument("--env-file", default=str(REPO_ROOT / ".env"))
    args = ap.parse_args()

    settings = Settings(_env_file=args.env_file)
    if not settings.sta_base_url:
        print("STA_BASE_URL is not set", file=sys.stderr)
        return 1

    session = requests.Session()
    session.headers["Accept"] = "application/json"
    auth = create_auth(settings)
    if auth is not None:
        auth.apply(session)
    fetcher = Fetcher(settings.sta_base_url, session)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"Service: {settings.sta_base_url}")
    things = load_datastreams(fetcher)
    n_ds = sum(len(t["datastreams"]) for t in things.values())
    print(f"Found {len(things)} Things, {n_ds} Datastreams")

    master_wb = Workbook(write_only=True)
    master = RollingSheet(
        master_wb, "All observations",
        ["Thing", "Datastream", "ObservedProperty", "Timestamp", "Value"],
        [22, 60, 40, 22, 14], set(),
    )

    total = 0
    t0 = time.time()
    used_files: set[str] = set()
    for i, (tid, thing) in enumerate(things.items(), 1):
        thing_name = thing["name"]
        fname = safe_filename(thing_name)
        if fname.lower() in used_files:
            fname = f"{fname} ({tid})"
        used_files.add(fname.lower())

        wb = Workbook(write_only=True)
        used_titles: set[str] = {"index"}
        index_ws = wb.create_sheet("Index")
        for col, w in zip("ABCDE", [32, 60, 40, 18, 14]):
            index_ws.column_dimensions[col].width = w
        index_ws.freeze_panes = "A2"
        header = []
        for h in ["Sheet", "Datastream", "ObservedProperty", "Unit", "Observations"]:
            c = WriteOnlyCell(index_ws, value=h)
            c.font = Font(bold=True)
            header.append(c)
        index_ws.append(header)
        index_rows: list[list[Any]] = []

        thing_count = 0
        for ds in thing["datastreams"]:
            ds_name = ds["name"]
            op_name = (ds.get("ObservedProperty") or {}).get("name", "")
            unit = (ds.get("unitOfMeasurement") or {}).get("symbol") or \
                   (ds.get("unitOfMeasurement") or {}).get("name") or ""
            sheet = RollingSheet(
                wb, short_datastream_name(ds_name, thing_name),
                ["Timestamp", "ObservedProperty", "Value"], [22, 40, 14], used_titles,
            )
            n = 0
            for ts, value in observations(fetcher, ds["@iot.id"], args.page_size):
                sheet.append([ts, op_name, value])
                master.append([thing_name, ds_name, op_name, ts, value])
                n += 1
            thing_count += n
            index_rows.append([", ".join(sheet.titles), ds_name, op_name, unit, n])

        for row in index_rows:
            index_ws.append(row)
        path = out_dir / f"{fname}.xlsx"
        wb.save(path)
        total += thing_count
        print(f"[{i}/{len(things)}] {thing_name}: {len(thing['datastreams'])} datastreams, "
              f"{thing_count:,} observations -> {path.name}  ({time.time() - t0:.0f}s)")

    master_path = out_dir / "all_observations.xlsx"
    print(f"Writing master workbook ({total:,} rows) ...")
    master_wb.save(master_path)
    print(f"Done: {total:,} observations, master sheets: {master.titles} ({time.time() - t0:.0f}s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
