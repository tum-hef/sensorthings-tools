# sensorthings-tools

A Python CLI client and library for the [OGC SensorThings API](https://www.ogc.org/standard/sensorthings/).

Installs two equivalent commands: `sensorthings-tools` and the shorter `statools`. Import it in Python as `sensorthings_tools`.

## Features

- Full CRUD for all six STA entity types: Things, Locations, Datastreams, Sensors, ObservedProperties, Observations
- Automatic pagination following `@iot.nextLink` — with a hard client-side `--top` limit
- Three auth modes: none, HTTP Basic, Keycloak OIDC (Resource Owner Password Credentials)
- Export `list` results to **JSON** or **CSV** files via `--output` / `--format`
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
