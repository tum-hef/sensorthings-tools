"""Create Thing entities (with nested Locations and Datastreams) from an Excel file.

Reads device rows from the Excel spreadsheet and performs one deep insert per row
on the SensorThings API Things endpoint.  The inserts are sent as JSON batches
(--batch-size), which requires FROST-Server.  Rows refused in a batch are sent
again one at a time.  The JSON payload is built
from the template file supplied via --template (defaults to the bundled
thing_location_ds-template.json).

Configuration is read from the project .env file or environment variables
(STA_BASE_URL, STA_AUTH_TYPE, STA_USERNAME, STA_PASSWORD, …).

Usage
-----
    python scripts/create_things_from_excel.py \
        --excel path/to/bf5_nodes.xlsx \
        --template path/to/thing_location_ds-template.json \
        [--batch-size 50] [--dry-run]
"""

from __future__ import annotations
from sensorthings_tools.config import get_settings
from sensorthings_tools.client.exceptions import STAClientError
from sensorthings_tools.client.base import STAClient
from sensorthings_tools.client.batch import Batch
from sensorthings_tools.auth.factory import create_auth

import argparse
import copy
import json
import logging
import sys
from pathlib import Path

import openpyxl

# Allow running from the repo root without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


# ---------------------------------------------------------------------------
# Placeholder substitution
# ---------------------------------------------------------------------------


def _substitute(obj: object, mapping: dict[str, str]) -> object:
    """Recursively replace placeholder strings in *obj* (dict / list / str)."""
    if isinstance(obj, dict):
        return {k: _substitute(v, mapping) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_substitute(item, mapping) for item in obj]
    if isinstance(obj, str):
        for placeholder, value in mapping.items():
            obj = obj.replace(f"{{{placeholder}}}", value)
        return obj
    return obj


def build_payload(template: dict, row: dict) -> dict:
    """Return a deep copy of *template* with all placeholders replaced."""
    mapping = {
        "THING_DESCRIPTION": str(row["Description"]),
        "DEV_EUI":           str(row["DevEUI"]),
        "POSITION":          str(row["Position"]),
        "WEATHER_STATION":   str(row["Agri-PV Weather Station"]),
        "LATITUDE":          str(row["Latitude"]),
        "LONGITUDE":         str(row["Longitude"]),
    }
    payload = _substitute(copy.deepcopy(template), mapping)

    # Unwrap Feature wrapper and ensure coordinates are numeric.
    for loc in payload.get("Locations", []):
        loc_geom = loc.get("location", {})
        if loc_geom.get("type") == "Feature":
            inner = loc_geom.get("geometry", {})
            loc["location"] = inner
            loc_geom = inner
        coords = loc_geom.get("coordinates")
        if coords and len(coords) == 2:
            try:
                loc_geom["coordinates"] = [float(coords[0]), float(coords[1])]
            except (ValueError, TypeError):
                pass

    return payload


# ---------------------------------------------------------------------------
# Excel reading
# ---------------------------------------------------------------------------

REQUIRED_COLUMNS = {"Description", "DevEUI", "Latitude", "Longitude",
                    "Agri-PV Weather Station", "Position"}


def read_excel(path: Path) -> list[dict]:
    """Return a list of row dicts (one per device) from the Excel sheet."""
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb.active

    headers = [cell.value for cell in ws[1]]
    missing = REQUIRED_COLUMNS - set(headers)
    if missing:
        raise ValueError(f"Excel is missing required columns: {missing}")

    rows = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        record = dict(zip(headers, row))
        # Skip empty rows (no Description)
        if not record.get("Description"):
            continue
        rows.append(record)
    return rows


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create SensorThings API Things from an Excel file."
    )
    parser.add_argument(
        "--excel", required=True, type=Path,
        help="Path to the Excel file containing device rows.",
    )
    parser.add_argument(
        "--template", required=True, type=Path,
        help="Path to the JSON template file.",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Print payloads without sending any requests.",
    )
    parser.add_argument(
        "--batch-size", type=int, default=50,
        help="Number of Things to send per request (default: 50).",
    )
    args = parser.parse_args()
    if args.batch_size < 1:
        parser.error("--batch-size must be at least 1")
    return args


def main() -> None:
    args = parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(levelname)-8s  %(message)s",
    )
    log = logging.getLogger("create_things")

    # Load template
    template_path: Path = args.template
    if not template_path.is_file():
        log.error("Template file not found: %s", template_path)
        sys.exit(1)
    template: dict = json.loads(template_path.read_text(encoding="utf-8"))

    # Load Excel rows
    excel_path: Path = args.excel
    if not excel_path.is_file():
        log.error("Excel file not found: %s", excel_path)
        sys.exit(1)
    rows = read_excel(excel_path)
    log.info("Read %d device rows from %s", len(rows), excel_path.name)

    if args.dry_run:
        for row in rows:
            payload = build_payload(template, row)
            print(json.dumps(payload, indent=2, ensure_ascii=False))
            print("-" * 60)
        return

    # Build client from settings (.env / env vars)
    settings = get_settings()
    if not settings.sta_base_url:
        log.error(
            "STA_BASE_URL is not set.  Add it to .env or set the environment variable."
        )
        sys.exit(1)

    auth = create_auth(settings)
    client = STAClient(settings.sta_base_url, auth=auth)

    created = 0
    failed = 0
    for start in range(0, len(rows), args.batch_size):
        chunk = rows[start:start + args.batch_size]
        payloads = [build_payload(template, row) for row in chunk]
        batch = Batch()
        for payload in payloads:
            batch.create("Things", payload)
        try:
            results = client.batch(batch)
        except STAClientError as exc:
            # The server may have applied part of the batch, so don't go on blindly.
            log.error("Stopped at device rows %d to %d: %s",
                      start + 1, start + len(chunk), exc)
            log.info("%d created, %d failed, %d unknown, %d not sent.", created, failed,
                     len(chunk), len(rows) - start - len(chunk))
            sys.exit(1)
        for row, payload, result in zip(chunk, payloads, results):
            description = row["Description"]
            if result.ok:
                log.info("Created Thing '%s'  (%s)", description,
                         (result.location or "?").rsplit("/", 1)[-1])
                created += 1
            elif result.status == 0:
                log.error("Failed to create Thing '%s': %s", description, result.error)
                failed += 1
            else:
                # After one failure, FROST-Server may refuse the rest of a batch
                # as well, and it does not say why. On its own, the request
                # either works or returns the actual error message.
                try:
                    entity = client.create("Things", payload)
                    log.info("Created Thing '%s'  (Things(%s))", description,
                             entity.get("@iot.id", "?"))
                    created += 1
                except STAClientError as exc:
                    log.error("Failed to create Thing '%s': %s", description, exc)
                    failed += 1

    log.info("Done — %d created, %d failed.", created, failed)
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
