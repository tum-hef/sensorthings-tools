"""Patch Locations whose geometry is wrapped in a GeoJSON Feature.

Fetches all Location entities and, for any whose ``location`` field has
``type == "Feature"``, extracts the inner ``geometry`` (a Point) and PATCHes
the entity so the ``location`` field is the Point directly:

    Before:
        "location": {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]}}

    After:
        "location": {"type": "Point", "coordinates": [lon, lat]}

Configuration is read from the project .env file or environment variables
(STA_BASE_URL, STA_AUTH_TYPE, STA_USERNAME, STA_PASSWORD, …).

Usage
-----
    python scripts/fix_location_geometry.py [--dry-run]
"""

from __future__ import annotations
from sensorthings_tools.config import get_settings
from sensorthings_tools.client.exceptions import STAClientError
from sensorthings_tools.client.base import STAClient
from sensorthings_tools.auth.factory import create_auth

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fix Location geometry from Feature wrapper to bare Point."
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Print what would be patched without sending any requests.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(levelname)-8s  %(message)s",
    )
    log = logging.getLogger("fix_location_geometry")

    settings = get_settings()
    if not settings.sta_base_url:
        log.error(
            "STA_BASE_URL is not set. Add it to .env or set the environment variable.")
        sys.exit(1)

    auth = create_auth(settings)
    client = STAClient(settings.sta_base_url, auth=auth)

    try:
        locations = client.list("Locations")
    except STAClientError as exc:
        log.error("Failed to fetch Locations: %s", exc)
        sys.exit(1)

    log.info("Fetched %d Location(s).", len(locations))

    patched = 0
    skipped = 0
    failed = 0

    for loc in locations:
        iot_id = loc.get("@iot.id")
        name = loc.get("name", "<unnamed>")
        geometry = loc.get("location", {})

        if geometry.get("type") != "Feature":
            log.debug(
                "Location %s ('%s') already has correct format — skipping.", iot_id, name)
            skipped += 1
            continue

        # Extract the bare geometry from inside the Feature wrapper.
        inner = geometry.get("geometry")
        if not inner:
            log.warning(
                "Location %s ('%s') has Feature type but no 'geometry' key — skipping.", iot_id, name)
            skipped += 1
            continue

        if args.dry_run:
            log.info(
                "[DRY-RUN] Would PATCH Location %s ('%s')  location -> %s",
                iot_id, name, inner,
            )
            patched += 1
            continue

        try:
            client.patch("Locations", iot_id, {"location": inner})
            log.info("Patched Location %s ('%s').", iot_id, name)
            patched += 1
        except STAClientError as exc:
            log.error("Failed to patch Location %s ('%s'): %s",
                      iot_id, name, exc)
            failed += 1

    log.info(
        "Done — %d patched, %d skipped (already correct), %d failed.",
        patched, skipped, failed,
    )
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
