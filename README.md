# sensorthings-tools

A Python CLI client and library for the [OGC SensorThings API](https://www.ogc.org/standard/sensorthings/).

Installs two equivalent commands: `sensorthings-tools` and the shorter `statools`. Import it in Python as `sensorthings_tools`.

## Features

- Full CRUD for all six STA entity types: Things, Locations, Datastreams, Sensors, ObservedProperties, Observations
- Automatic pagination following `@iot.nextLink` — with a hard client-side `--top` limit
- Three auth modes: none, HTTP Basic, Keycloak OIDC (Resource Owner Password Credentials)
- Export `list` results to **JSON** or **CSV** files via `--output` / `--format`
- Import observations from Excel and CSV tables
- Clean up observations: remove duplicates, or delete everything or a time period
- Batch requests: send many operations in one call, optionally all-or-nothing
- Rich terminal output (tables, syntax-highlighted JSON panels)
- Zero-flag operation via `.env` file or environment variables

## Requirements

- Python ≥ 3.11
- Conda environment or virtualenv with the dependencies below

## Installation

```bash
pip install -e .
```

Or with conda:

```bash
conda run -n <env> pip install -e .
```

## Configuration

Settings are loaded from environment variables or a `.env` file in the working directory.

| Variable | Description | Default |
|---|---|---|
| `STA_BASE_URL` | STA root URL (e.g. `https://host/v1.1/`) | — |
| `STA_AUTH_TYPE` | `none` / `basic` / `keycloak` | `none` |
| `STA_USERNAME` | Username for basic / keycloak auth | — |
| `STA_PASSWORD` | Password | — |
| `STA_KEYCLOAK_URL` | Keycloak base URL | — |
| `STA_KEYCLOAK_REALM` | Keycloak realm | — |
| `STA_KEYCLOAK_CLIENT_ID` | Keycloak client ID | — |
| `STA_KEYCLOAK_CLIENT_SECRET` | Keycloak client secret | — |

Example `.env`:

```dotenv
STA_BASE_URL=https://example.com/FROST-Server/v1.0/
STA_AUTH_TYPE=keycloak
STA_USERNAME=user@example.com
STA_PASSWORD=secret
STA_KEYCLOAK_URL=https://keycloak.example.com/
STA_KEYCLOAK_REALM=master
STA_KEYCLOAK_CLIENT_ID=frost_client
STA_KEYCLOAK_CLIENT_SECRET=abc123
```

## Usage

```bash
# Show help
statools --help
statools thing --help

# List Things (Rich table)
statools thing list

# List with OData filters and a hard result limit
statools thing list --filter "name eq 'Station A'" --top 10

# Export to JSON
statools thing list --output things.json

# Export to CSV
statools observation list --top 500 --output observations.csv --format csv

# Get a single entity
statools datastream get 42

# Create from inline JSON
statools thing create --data '{"name": "My Thing", "description": "test"}'

# Create from a file
statools sensor create --file sensor.json

# Delete (with confirmation prompt)
statools thing delete 7

# Delete without prompt
statools thing delete 7 --yes

# Override URL and auth inline
statools --url https://other.host/v1.1 --auth-type basic \
      --username admin --password secret \
      thing list --top 5
```

### Commands per entity

Every entity type exposes the same four commands:

| Command | Description |
|---|---|
| `list` | Fetch all (paginated); print table or write to file |
| `get <id>` | Fetch a single entity by `@iot.id` |
| `create` | POST a new entity from `--data JSON` or `--file path` |
| `delete <id>` | DELETE an entity (`--yes` to skip prompt) |

Entity prefixes: `thing`, `location`, `datastream`, `sensor`, `observed-property`, `observation`.

### Import observations from a table

`statools observation import` reads observations from an Excel (`.xlsx`) or CSV file. It sends them as [batch requests](#batch-requests), so it needs FROST-Server.

**One table per Datastream:** give the Datastream's ID.

```bash
statools observation import --file station.xlsx \
      --phenomenon-time-column Time --value-column Temperature \
      --datastream 42 --timezone Europe/Berlin
```

**One table for many Datastreams:** name the column that holds the Datastream IDs.

```bash
statools observation import --file all.csv \
      --phenomenon-time-column Time --value-column Value \
      --datastream-column DatastreamID --timezone UTC
```

Add `--dry-run` to check the table and see what would be imported, without sending anything.

| Option | Use it when |
|---|---|
| `--timezone` | Times don't state a time zone, as is always the case for Excel dates |
| `--time-format` | Times are text in another format than ISO 8601, e.g. `'%d.%m.%Y %H:%M'` |
| `--phenomenon-time-column` twice | The date and the time are in separate columns |
| `--result-time-column` | The table has a column for the `resultTime` (default: the time of the import) |
| `--decimal ,` | Numbers are text with a decimal comma |
| `--sheet` | The data is not on the first Excel sheet |
| `--header-row` | The column names are not in the first row |
| `--delimiter`, `--encoding` | A CSV file is not read correctly |
| `--start-row` | You want to continue an interrupted import |
| `--batch-size` | The server rejects large requests (default: 1000 observations) |

- The whole table is checked first. If any row has a problem, nothing is imported.
- Rows without a value are left out.
- If the server refuses a row, the import stops and tells you which `--start-row` to continue with.
- Importing the same table twice creates every observation twice.

### Clean up observations

These commands delete many observations at once. Each shows what it is about to delete and asks for confirmation. There is no undo, so try `--dry-run` first.

**They apply to all Datastreams on the server, unless you pass `--datastream`.**

```bash
# Remove duplicates: observations of a Datastream with the same phenomenonTime
statools observation deduplicate

# Delete a time period
statools observation delete-period \
      --from 2024-01-01 --to 2024-01-31 --timezone Europe/Berlin

# Delete all observations
statools observation delete-all

# Only in certain Datastreams
statools observation deduplicate --datastream 42 --datastream 43
```

| Option | Effect |
|---|---|
| `--datastream` | Clean up only this Datastream. Repeat it for several |
| `--dry-run` | Show what would be deleted, without deleting |
| `--yes` | Don't ask for confirmation |

- **Duplicates:** the observation that was added first is kept, or the last one with `--keep last`. You are warned if duplicates have different results.
- **Time periods:** both `--from` and `--to` are included, and a date given as `--to` includes that whole day. Leave one out for an open-ended period. Observations that cover a time span are only deleted if all of it lies within the period.
- **Interruptions:** run the same command again to delete the rest.

### Batch requests

`statools batch` sends several requests in one call, using FROST-Server's [JSON batch extension](https://fraunhoferiosb.github.io/FROST-Server/extensions/JsonBatchRequest.html).

```bash
statools batch --file batch.json
statools batch --file batch.json --output responses.json
```

This example creates a Thing and a Datastream for it, using an existing Sensor and ObservedProperty:

```json
{
  "requests": [
    {
      "id": "station",
      "atomicityGroup": "setup",
      "method": "post",
      "url": "Things",
      "body": {"name": "Station A", "description": "Weather station"}
    },
    {
      "id": "temperature",
      "atomicityGroup": "setup",
      "method": "post",
      "url": "$station/Datastreams",
      "body": {
        "name": "Temperature",
        "description": "Air temperature",
        "observationType": "http://www.opengis.net/def/observationType/OGC-OM/2.0/OM_Measurement",
        "unitOfMeasurement": {"name": "degree Celsius", "symbol": "°C", "definition": "ucum:Cel"},
        "Sensor": {"@iot.id": 1},
        "ObservedProperty": {"@iot.id": 1}
      }
    }
  ]
}
```

- **Groups:** requests with the same `atomicityGroup` succeed or fail together, and must be next to each other. Requests without one are independent, but after a failure FROST-Server may refuse the rest of the batch with HTTP 500. Send those again.
- **References:** `$station` refers to the entity from an earlier request in the same group.
- **Conditions:** `"if": "not $search"` runs a request only if the earlier query `search` in the same group found nothing. Use this to create an entity only if it doesn't exist yet.
- **URLs:** write them as plain text. FROST-Server rejects `%20` and similar inside a batch.
- **Queries:** each one returns a single page of results.

The command exits with status 1 if any request fails. It also marks requests that were undone because their group failed, which the server itself reports as successful. Batches that delete entities ask for confirmation unless you pass `--yes`.

The same from Python:

```python
from sensorthings_tools.client import Batch, STAClient

batch = Batch()
thing = batch.create("Things", {"name": "Station A", "description": "Weather station"}, group="setup")
batch.add("patch", f"${thing}", {"description": "Moved to the roof"}, group="setup")

for result in STAClient("https://example.com/v1.1").batch(batch):
    print(result.request.id, result.ok, result.status, result.location)
```

## Project layout

```
sensorthings_tools/
├── auth/          # Auth providers (none, basic, keycloak)
├── cli/           # Typer CLI commands, Rich output, shared helpers
├── client/        # STAClient HTTP client with pagination
├── models/        # Pydantic models (QueryParams)
└── config.py      # Pydantic-Settings configuration
```

See [docs/IMPLEMENTATION.md](docs/IMPLEMENTATION.md) for a detailed technical reference.
