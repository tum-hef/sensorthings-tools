"""Export a catalog sample (first N Observations per Datastream) from a SensorThings API service.

A lightweight companion to ``export_observations_to_excel.py`` for catalog
purposes: instead of every Observation, only the first ``--limit`` (default
100) Observations of each Datastream, ordered by phenomenonTime, are exported.

Each Thing is fetched with a single nested query (see
https://fraunhoferiosb.github.io/FROST-Server/sensorthingsapi/requestingData/STA-Expanding.html)::

    Things(<id>)
      ?$expand=Locations,
               Datastreams(
                 $orderby=id;
                 $top=1000;
                 $expand=Sensor,
                         ObservedProperty,
                         Observations($orderby=phenomenonTime asc,id asc;$top=100)
               )

Output (in --out-dir, default ``data/catalog/``):

* ``<Thing name>.json`` – the raw response of the nested query, unmodified
  apart from pretty-printing (indent 2).
* ``<Thing name>.xlsx`` – the same Observations in the same layout as the full
  export: an ``Index`` sheet plus one sheet per Datastream.
* ``all_observations.xlsx`` – master workbook, one sheet per device type.

The Excel files are built from the very response that is written to JSON, so
both always hold the same data.

Configuration is read from the project .env file or environment variables
(STA_BASE_URL, STA_AUTH_TYPE, ...).

Usage
-----
    python scripts/export_catalog_sample.py [--out-dir data/catalog] [--limit 100]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import requests
from openpyxl import Workbook

SCRIPTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS_DIR.parent
sys.path.insert(0, str(SCRIPTS_DIR))

from export_observations_to_excel import (  # noqa: E402
    TS_HEADERS,
    Fetcher,
    MasterWriter,
    RollingSheet,
    convert_result,
    create_auth,
    device_type,
    ident_sort_key,
    new_sheet,
    parse_time,
    safe_filename,
    short_datastream_name,
)
from sensorthings_tools.config import Settings  # noqa: E402

DATASTREAMS_TOP = 1000


def nested_query(limit: int) -> dict[str, str]:
    """Query options for Things(<id>): the Thing with its Locations and its
    Datastreams, each with Sensor, ObservedProperty and the first ``limit``
    Observations."""
    observations = f"Observations($orderby=phenomenonTime asc,id asc;$top={limit})"
    datastreams = (
        f"Datastreams($orderby=id;$top={DATASTREAMS_TOP};"
        f"$expand=Sensor,ObservedProperty,{observations})"
    )
    return {"$expand": f"Locations,{datastreams}"}


def get_json(fetcher: Fetcher, path: str, params: dict[str, str]) -> Any:
    """GET a single (non-paginated) resource with retries; return the parsed JSON."""
    url = f"{fetcher.base_url}/{path.lstrip('/')}"
    for attempt in range(5):
        try:
            resp = fetcher.session.get(url, params=params, timeout=120)
            resp.raise_for_status()
            return resp.json()
        except requests.RequestException as exc:
            if attempt == 4:
                raise
            wait = 2 ** attempt
            print(f"    request failed ({exc}); retrying in {wait}s", file=sys.stderr)
            time.sleep(wait)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", default=str(REPO_ROOT / "data" / "catalog"),
                    help="Output folder (default: ./data/catalog)")
    ap.add_argument("--limit", type=int, default=100, help="Observations per Datastream (default: 100)")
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
    things = {
        t["@iot.id"]: {"name": t["name"]}
        for t in fetcher.paginate("Things", {"$select": "id,name", "$orderby": "id", "$top": "1000"})
    }
    print(f"Found {len(things)} Things; exporting the first {args.limit} Observations per Datastream")

    # Group Things by device type (in order of first appearance), then by number.
    type_order: dict[str, int] = {}
    for tid in sorted(things):
        thing = things[tid]
        thing["type"], thing["number"] = device_type(thing["name"])
        type_order.setdefault(thing["type"], len(type_order))
    ordered = sorted(
        things.items(),
        key=lambda kv: (type_order[kv[1]["type"]], ident_sort_key(kv[1]["number"]), kv[0]),
    )

    params = nested_query(args.limit)
    master = MasterWriter()
    total = 0
    t0 = time.time()
    used_files: set[str] = set()
    for i, (tid, thing) in enumerate(ordered, 1):
        data = get_json(fetcher, f"Things({tid})", params)
        thing_name = data.get("name", thing["name"])
        fname = safe_filename(thing_name)
        if fname.lower() in used_files:
            fname = f"{fname} ({tid})"
        used_files.add(fname.lower())

        json_path = out_dir / f"{fname}.json"
        json_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        datastreams = data.get("Datastreams", [])
        if "Datastreams@iot.nextLink" in data:
            print(f"    warning: {thing_name} has more than {DATASTREAMS_TOP} Datastreams; "
                  f"only the first {DATASTREAMS_TOP} are exported", file=sys.stderr)

        wb = Workbook(write_only=True)
        used_titles: set[str] = {"index"}
        index_ws = new_sheet(wb, "Index",
                             ["Sheet", "Datastream", "ObservedProperty", "Unit", "Observations"],
                             [32, 60, 40, 18, 14])
        index_rows: list[list[Any]] = []
        master_rows: list[list[Any]] = []

        for ds in datastreams:
            ds_name = ds.get("name", f"Datastream {ds.get('@iot.id')}")
            op_name = (ds.get("ObservedProperty") or {}).get("name", "")
            uom = ds.get("unitOfMeasurement") or {}
            unit = uom.get("symbol") or uom.get("name") or ""
            sheet = RollingSheet(
                wb, short_datastream_name(ds_name, thing_name),
                [*TS_HEADERS, "ObservedProperty", "Value"], [22, 22, 10, 40, 14], used_titles,
            )
            obs_list = ds.get("Observations", [])
            for obs in obs_list:
                utc, local, tzname = parse_time(obs.get("phenomenonTime"))
                value = convert_result(obs.get("result"))
                sheet.append([utc, local, tzname, op_name, value])
                master_rows.append([thing_name, ds_name, op_name, utc, local, tzname, value])
            index_rows.append([", ".join(sheet.titles), ds_name, op_name, unit, len(obs_list)])

        for row in index_rows:
            index_ws.append(row)
        xlsx_path = out_dir / f"{fname}.xlsx"
        wb.save(xlsx_path)
        master.add_thing(thing["type"], thing["number"], master_rows)
        total += len(master_rows)
        print(f"[{i}/{len(things)}] {thing_name}: {len(datastreams)} datastreams, "
              f"{len(master_rows):,} observations -> {xlsx_path.name}, {json_path.name}  "
              f"({time.time() - t0:.0f}s)")

    master_path = out_dir / "all_observations.xlsx"
    print(f"Writing master workbook ({total:,} rows) ...")
    for title, rows in master.save(master_path):
        print(f"  master sheet '{title}': {rows:,} rows")
    print(f"Done: {total:,} observations ({time.time() - t0:.0f}s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
