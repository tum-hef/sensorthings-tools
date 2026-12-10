from __future__ import annotations

import csv
import enum
import json
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax
from rich.table import Table

console = Console()
err_console = Console(stderr=True)


class OutputFormat(str, enum.Enum):
    """File format for --output results."""

    json = "json"
    csv = "csv"


def write_output(entities: list[dict[str, Any]], path: Path, fmt: OutputFormat) -> None:
    """Write *entities* to *path* in either JSON or CSV format.

    CSV values that are dicts/lists are serialised as JSON strings so every
    cell stays a scalar.
    """
    if fmt == OutputFormat.json:
        # Wrap GeoJSON Feature objects in a FeatureCollection so the output
        # is valid GeoJSON rather than a bare array.
        if entities and entities[0].get("type") == "Feature":
            payload: Any = {"type": "FeatureCollection", "features": entities}
        else:
            payload = entities
        path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    else:  # csv
        if not entities:
            path.write_text("", encoding="utf-8")
            return
        fieldnames = list(entities[0].keys())
        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(
                fh, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            for entity in entities:
                writer.writerow(
                    {
                        k: json.dumps(v, ensure_ascii=False) if isinstance(
                            v, (dict, list)) else v
                        for k, v in entity.items()
                    }
                )


# ── Column definitions per entity type ────────────────────────────────────────
# Each entry is (header, iot_key) where iot_key is the raw JSON key.
_DEFAULT_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "Things": [("ID", "@iot.id"), ("Name", "name"), ("Description", "description")],
    "Locations": [("ID", "@iot.id"), ("Name", "name"), ("Encoding", "encodingType")],
    "Datastreams": [
        ("ID", "@iot.id"),
        ("Name", "name"),
        ("Observation Type", "observationType"),
    ],
    "Sensors": [("ID", "@iot.id"), ("Name", "name"), ("Encoding", "encodingType")],
    "ObservedProperties": [
        ("ID", "@iot.id"),
        ("Name", "name"),
        ("Definition", "definition"),
    ],
    "Observations": [
        ("ID", "@iot.id"),
        ("Phenomenon Time", "phenomenonTime"),
        ("Result", "result"),
    ],
}
_FALLBACK_COLUMNS: list[tuple[str, str]] = [
    ("ID", "@iot.id"),
    ("Name", "name"),
]


def print_entity_table(entities: list[dict[str, Any]], entity_set: str) -> None:
    """Render entities as a Rich table."""
    columns = _DEFAULT_COLUMNS.get(entity_set, _FALLBACK_COLUMNS)

    table = Table(
        title=f"{entity_set} ({len(entities)} found)", show_lines=False)
    for header, _ in columns:
        table.add_column(header, style="cyan", overflow="fold")

    for entity in entities:
        row = [str(entity.get(key, "")) for _, key in columns]
        table.add_row(*row)

    console.print(table)


def print_entity(entity: dict[str, Any], title: str = "Entity") -> None:
    """Render a single entity as a Rich panel with JSON syntax highlighting."""
    json_str = json.dumps(entity, indent=2, ensure_ascii=False)
    syntax = Syntax(json_str, "json", theme="monokai", word_wrap=True)
    console.print(Panel(syntax, title=title, expand=False))


def print_success(msg: str) -> None:
    console.print(f"[bold green]:heavy_check_mark: {msg}[/bold green]")


def print_error(msg: str) -> None:
    err_console.print(f"[bold red]Error:[/bold red] {msg}")


def print_warning(msg: str) -> None:
    console.print(f"[bold yellow]⚠ Warning:[/bold yellow] {msg}")
