# sensorthings-tools — Implementation Reference

`sensorthings-tools` is a Python package that provides both a **CLI client** and an importable **library** for the [OGC SensorThings API (STA)](https://www.ogc.org/standards/sensorthings). It is built on top of Typer, Rich, Pydantic v2, and `requests`.

---

## Package Layout

```
sensorthings_tools/
├── __init__.py
├── config.py                  # Pydantic-Settings config (env / .env)
├── logger.py                  # Rotating-file + stderr logger factory
├── tables.py                  # Reading observations from Excel and CSV
│
├── models/                    # Pydantic data models
│   ├── query_params.py        # OData query option wrapper
│   ├── batch.py               # BatchRequest, BatchResult
│   ├── thing.py
│   ├── location.py
│   ├── datastream.py
│   ├── sensor.py
│   ├── observed_property.py
│   └── observation.py
│
├── auth/                      # Pluggable auth providers
│   ├── base.py                # AuthProvider ABC
│   ├── basic.py               # HTTP Basic
│   ├── keycloak.py            # Keycloak password-grant
│   └── factory.py             # create_auth(settings) factory
│
├── client/                    # HTTP client
│   ├── entity_sets.py         # EntitySet enum
│   ├── exceptions.py          # Typed exceptions
│   ├── batch.py               # Batch builder
│   └── base.py                # STAClient
│
└── cli/                       # Typer CLI
    ├── main.py                # Root app + global options
    ├── context.py             # CLIContext dataclass + build_context()
    ├── output.py              # Rich rendering helpers
    ├── _shared.py             # Shared helpers (payload loader, query builder)
    ├── batch.py               # batch command
    ├── things.py
    ├── locations.py
    ├── datastreams.py
    ├── sensors.py
    ├── observed_properties.py
    ├── observations.py
    ├── observation_import.py  # observation import command
    └── observation_cleanup.py # observation deduplicate / delete-period / delete-all
```

---

## Installation

```bash
pip install -e .          # editable install from pyproject.toml
```

Requires **Python ≥ 3.11** and setuptools ≥ 68 (build backend: `setuptools.build_meta`).

### Dependencies

| Package | Role |
|---------|------|
| `typer[all]>=0.9` | CLI framework (shellingham + rich extras) |
| `rich>=13` | Terminal table, panel, and syntax rendering |
| `pydantic>=2` | Data models and validation |
| `pydantic-settings>=2` | Settings from env vars / `.env` files |
| `requests>=2.31` | HTTP client |
| `python-dotenv>=1` | `.env` file loading |

---

## Configuration (`sensorthings_tools/config.py`)

Settings are managed via `pydantic-settings`. Values can be provided in any of:
- environment variables
- a `.env` file in the working directory
- CLI flags (overrides loaded settings at runtime)

| Setting | Env var | Default | Description |
|---------|---------|---------|-------------|
| Service URL | `STA_BASE_URL` | `""` | STA endpoint (trailing slash stripped automatically) |
| Auth type | `STA_AUTH_TYPE` | `"none"` | `none` \| `basic` \| `keycloak` |
| Username | `STA_USERNAME` | `""` | Used by basic and keycloak auth |
| Password | `STA_PASSWORD` | `""` | Used by basic and keycloak auth |
| Keycloak URL | `STA_KEYCLOAK_URL` | `""` | Keycloak server base URL |
| Realm | `STA_KEYCLOAK_REALM` | `""` | Keycloak realm name |
| Client ID | `STA_KEYCLOAK_CLIENT_ID` | `""` | Keycloak client ID |
| Client secret | `STA_KEYCLOAK_CLIENT_SECRET` | `""` | Optional client secret |
| Log file | `STA_LOG_FILE` | `logs/sta.log` | Rotating log file path |
| Verbose | `STA_VERBOSE` | `false` | Enable DEBUG-level console output |

### `.env` example

```dotenv
STA_BASE_URL=https://example.com/v1.1
STA_AUTH_TYPE=basic
STA_USERNAME=admin
STA_PASSWORD=secret
```

---

## Auth Providers (`sensorthings_tools/auth/`)

All providers implement the `AuthProvider` ABC (`base.py`):

```python
class AuthProvider(ABC):
    @abstractmethod
    def apply(self, session: requests.Session) -> None: ...
```

### `BasicAuthProvider`
Sets `session.auth = HTTPBasicAuth(username, password)`.

### `KeycloakPasswordAuth`
Implements the OAuth 2.0 Resource Owner Password Credentials grant:

1. **`_fetch_token()`** — POST to `{keycloak_url}/realms/{realm}/protocol/openid-connect/token` with `grant_type=password`.
2. **`_refresh()`** — exchanges the cached refresh token for a new access token.
3. **`_ensure_token()`** — called before every request; triggers a refresh 30 seconds before the access token expires, falling back to a full re-auth if the refresh token is missing.
4. Injects `Authorization: Bearer <token>` via a custom `requests.AuthBase` subclass (`_BearerAuth`).

### `create_auth(settings)` factory
Returns the correct provider (or `None` for `auth_type="none"`) based on `settings.sta_auth_type`.

---

## HTTP Client (`sensorthings_tools/client/`)

### `EntitySet` enum

```python
class EntitySet(str, Enum):
    THINGS               = "Things"
    LOCATIONS            = "Locations"
    DATASTREAMS          = "Datastreams"
    SENSORS              = "Sensors"
    OBSERVED_PROPERTIES  = "ObservedProperties"
    OBSERVATIONS         = "Observations"
```

### Exceptions

| Exception | Trigger |
|-----------|---------|
| `STAClientError` | Base class; any non-2xx response |
| `STANotFoundError` | HTTP 404 |
| `STAAuthError` | HTTP 401 or 403 |

### `STAClient`

```python
STAClient(base_url, auth=None, logger=None)
```

| Method | Description |
|--------|-------------|
| `get_root()` | Fetch the API service root document |
| `list(entity_set, params)` | Return all entities, following `@iot.nextLink` pagination |
| `get(entity_set, id, params)` | Fetch a single entity by `@iot.id` |
| `create(entity_set, payload)` | POST a new entity; returns the created entity dict |
| `delete(entity_set, id)` | DELETE an entity by `@iot.id` |
| `patch(entity_set, id, payload)` | PATCH (partial update) an entity |
| `batch(batch, timeout)` | Send a `Batch` in one call; returns a `BatchResult` per request |

#### Pagination (`_paginate`)

`list()` delegates to `_paginate()`, which:
1. Issues the first GET with the OData query params.
2. Reads `@iot.nextLink` from the response body.
3. Follows next-links without re-attaching params (they are already encoded in the server-provided URL). Links that lead to another server, because of a wrong service root, are rewritten to the configured one.
4. Yields entity dicts across all pages as a flat stream, stopping early when `max_results` is reached.

When `params.top` is set, `list()` passes it as `max_results` to `_paginate()`. This enforces the limit **client-side**, so `--top N` always returns at most N results even if the server ignores `$top` or uses a larger page size.

---

#### Batch requests (`client/batch.py`, `models/batch.py`)

`batch()` POSTs a `Batch` to `$batch`, following FROST-Server's [JSON batch extension](https://fraunhoferiosb.github.io/FROST-Server/extensions/JsonBatchRequest.html). Failing requests do not raise; check `BatchResult.ok`. `STAClientError` means the batch as a whole failed.

Some behaviour makes up for things FROST-Server (2.6.0) does not report:

| Server behaviour | What the client does |
|---|---|
| When a group fails, the requests before the failure are undone but still report `201` | `Batch.match()` sets `rolled_back`, so `ok` is false |
| A group whose requests are not adjacent is split into separate transactions | `Batch.validate()` raises `ValueError` |
| An `if` that refers to an id outside its group is treated as "not found" | `Batch.validate()` raises `ValueError` |
| An unknown field stops the batch after earlier requests were applied | `BatchRequest` rejects unknown fields |
| After a failure, later ungrouped requests may be refused with HTTP 500 | Nothing, as the status is correct; `create_things_from_excel.py` sends them again one by one |
| Some failed responses have no `id` | `Batch._align()` falls back to the order of the responses |
| URLs inside a batch are not percent-decoded | `Batch.get()` sends them as plain text |

Redirects are not followed: a login page would otherwise be taken as the answer.

---

## OData Query Params (`sensorthings_tools/models/query_params.py`)

```python
class QueryParams(BaseModel):
    filter:  str | None = None   # $filter
    select:  str | None = None   # $select
    expand:  str | None = None   # $expand
    top:     int | None = None   # $top
    skip:    int | None = None   # $skip
    count:   bool | None = None  # $count
    orderby: str | None = None   # $orderby
```

`to_dict()` returns only the non-`None` fields as `{"$top": "5", ...}` ready to pass to `requests` as `params`.

---

## CLI (`sensorthings_tools/cli/`)

### Entry point

```
sensorthings-tools = "sensorthings_tools.cli.main:app"
statools = "sensorthings_tools.cli.main:app"
```

Invoked as `statools [GLOBAL OPTIONS] <entity> <command> [COMMAND OPTIONS]`.

### Global options (available on every subcommand)

| Flag | Env var | Description |
|------|---------|-------------|
| `--url / -u` | `STA_BASE_URL` | STA endpoint URL |
| `--auth-type` | `STA_AUTH_TYPE` | `none` \| `basic` \| `keycloak` |
| `--username` | `STA_USERNAME` | |
| `--password` | `STA_PASSWORD` | |
| `--keycloak-url` | `STA_KEYCLOAK_URL` | |
| `--realm` | `STA_KEYCLOAK_REALM` | |
| `--client-id` | `STA_KEYCLOAK_CLIENT_ID` | |
| `--client-secret` | `STA_KEYCLOAK_CLIENT_SECRET` | |
| `--verbose / -v` | `STA_VERBOSE` | Enable debug logging |

When called with `--url` but no subcommand, the API root document is displayed.

### `CLIContext` (`cli/context.py`)

`build_context()` loads `Settings` from env/`.env`, applies any non-`None` CLI overrides via `model_copy(update=...)`, then constructs:

```python
@dataclass
class CLIContext:
    settings: Settings
    client:   STAClient
    verbose:  bool
    logger:   logging.Logger
```

The context is stored in Typer's `ctx.obj` and retrieved by each subcommand via `get_cli_context(ctx)`.

### Entity sub-apps

Each entity type has its own Typer sub-app registered on the root app:

| Sub-app | Prefix |
|---------|--------|
| `things_app` | `thing` |
| `locations_app` | `location` |
| `datastreams_app` | `datastream` |
| `sensors_app` | `sensor` |
| `observed_properties_app` | `observed-property` |
| `observations_app` | `observation` |

Every sub-app exposes five commands:

#### `list`
```
statools thing list [--filter EXPR] [--select FIELDS] [--expand EXPR]
                 [--top N] [--skip N] [--count/--no-count] [--orderby EXPR]
                 [--output FILE] [--format json|csv]
```
Fetches all entities (with pagination) and renders a Rich table. When `--output` is given the results are written to a file instead; `--format` controls whether it is JSON (default) or CSV. Nested values in CSV cells are serialised as JSON strings.

#### `get <id>`
```
statools thing get <ID> [--expand EXPR]
```
Fetches a single entity and renders it as a syntax-highlighted JSON panel.

#### `create`
```
statools thing create [--data '{"name": "..."}'] [--file payload.json]
```
POSTs a new entity from an inline JSON string or a file.

#### `delete <id>`
```
statools thing delete <ID> [--yes]
```
Deletes an entity. Prompts for confirmation unless `--yes` is passed.

#### `patch <id>`
```
statools thing patch <ID> [--data '{"name": "..."}'] [--file payload.json]
```
Sends a PATCH (partial update) for an entity. Only the provided fields are updated. Accepts an inline JSON string (`--data`) or a file path (`--file`). Displays the updated entity on success.

### `batch` (`cli/batch.py`)
```
statools batch [--data '{"requests": [...]}'] [--file batch.json] [--output FILE] [--yes]
```
Sends a JSON batch and shows one row per request. `GET` results are printed unless `--output` is given. Exits with status 1 if any request was not applied, and asks for confirmation if the batch contains deletes.

### `observation import` (`cli/observation_import.py`, `tables.py`)
```
statools observation import --file FILE --phenomenon-time-column NAME --value-column NAME
                 (--datastream ID | --datastream-column NAME) [--result-time-column NAME] [--timezone TZ] [--dry-run] ...
```
1. `tables.read_table()` opens the Excel or CSV file. Rows keep their number in the file, for error messages.
2. The Datastreams are fetched in one batch, to check that they exist and to get their `observationType`.
3. `tables.parse_timestamp()` and `tables.parse_result()` convert each row. Times become UTC; a time without a time zone is an error unless `--timezone` is given. Without a result time column, or where its cell is empty, `resultTime` is the time the import started. Results must fit the `observationType`, e.g. be numeric for `OM_Measurement`.
4. If any row has an error, the import stops here. Otherwise the observations are sent in batches of `--batch-size`.

Each batch is one atomicity group, so it is imported fully or not at all. The import stops at the first failure and reports the row to continue from.

### Observation cleanup (`cli/observation_cleanup.py`)
```
statools observation deduplicate   [--datastream ID ...] [--keep first|last] [--dry-run] [--yes]
statools observation delete-period [--datastream ID ...] [--from TIME] [--to TIME] [--timezone TZ] [--dry-run] [--yes]
statools observation delete-all    [--datastream ID ...] [--dry-run] [--yes]
```
Without `--datastream`, they apply to all Datastreams. All three first fetch the ids of the observations to delete, per Datastream. They then show a summary, ask for confirmation, and delete exactly those ids in batches. Observations added in the meantime are not affected.

Deleting is not atomic. If it is interrupted or the server refuses a request, running the command again deletes the rest. FROST-Server's Filtered Delete extension would be faster, but is not available on every server.

### Rich output (`cli/output.py`)

| Function | Output |
|----------|--------|
| `print_entity_table(entities, entity_set)` | Rich `Table` with entity-specific columns |
| `print_entity(entity, title)` | Rich `Panel` with Monokai JSON syntax highlighting |
| `print_success(msg)` | Green `✓` message |
| `print_error(msg)` | Red `✗` message to stderr |
| `print_warning(msg)` | Yellow `⚠` message |
| `write_output(entities, path, fmt)` | Write to file; `fmt` is `OutputFormat.json` or `OutputFormat.csv` |

`OutputFormat` is a `str`-based enum (`json` / `csv`) used by the `--format` CLI option.

Default table columns per entity type:

| Entity | Columns |
|--------|---------|
| Things | ID, Name, Description |
| Locations | ID, Name, Encoding Type |
| Datastreams | ID, Name, Observation Type |
| Sensors | ID, Name, Encoding Type |
| ObservedProperties | ID, Name, Definition |
| Observations | ID, Phenomenon Time, Result |

---

## Usage Examples

```bash
# List 5 Things from a public endpoint
statools --url https://iot.hamburg.de/v1.1 thing list --top 5

# Get a single Datastream
statools --url https://iot.hamburg.de/v1.1 datastream get 42

# Filter observations by phenomenon time
statools --url https://example.com/v1.1 observation list \
  --filter "phenomenonTime gt 2024-01-01T00:00:00Z"

# Create a Thing from a JSON file (with basic auth)
statools --url https://example.com/v1.1 \
      --auth-type basic --username admin --password secret \
      thing create --file new_thing.json

# Delete a Sensor (skip confirmation)
statools --url https://example.com/v1.1 sensor delete 7 --yes

# Use a .env file instead of passing flags every time
echo "STA_BASE_URL=https://example.com/v1.1" > .env
statools thing list

# Export all Things to JSON
statools thing list --output things.json

# Export 100 Observations to CSV
statools observation list --top 100 --output observations.csv --format csv

# Expand Locations for every Thing (location field contains a GeoJSON geometry)
statools thing list --expand "Locations"

# Expand only the GeoJSON location geometry (omit other Location fields)
statools thing list --expand "Locations(\$select=location)"

# Save Things with their Locations to JSON
statools thing list --expand "Locations(\$select=location)" --output things_locations.json
```

### Things with Locations (Python client)

```python
from sensorthings_tools.client.base import STAClient
from sensorthings_tools.models.query_params import QueryParams

client = STAClient("http://your-server/v1.1")

things = client.list(
    "Things",
    params=QueryParams(
        expand="Locations($select=location)",
        select="name,description,@iot.id",
    )
)

# Each thing has a "Locations" list; the "location" field is a GeoJSON geometry.
for thing in things:
    for loc in thing.get("Locations", []):
        print(thing["name"], loc["location"])
        # e.g. {'type': 'Point', 'coordinates': [13.404, 52.520]}
```

To request the entire response as a GeoJSON `FeatureCollection` (a FROST-Server
extension via `$resultFormat=GeoJSON`), use the underlying session directly:

```python
resp = client._session.get(
    client._url("Things"),
    params={
        "$expand": "Locations($select=location)",
        "$resultFormat": "GeoJSON",
    },
    timeout=30,
)
resp.raise_for_status()
geojson = resp.json()  # proper GeoJSON FeatureCollection
```

Or extend `QueryParams` to support the parameter natively:

```python
from sensorthings_tools.models.query_params import QueryParams as _Base

class QueryParamsExt(_Base):
    result_format: str | None = None

    def to_dict(self):
        d = super().to_dict()
        if self.result_format is not None:
            d["$resultFormat"] = self.result_format
        return d

things = client.list(
    "Things",
    params=QueryParamsExt(
        expand="Locations($select=location)",
        result_format="GeoJSON",
    ),
)
```

---

## Known Behaviour Notes

- **`--top` is a hard client-side limit.** `$top=N` is sent to the server as a hint (the server may use it as the page size), and the client also enforces the limit locally — iteration stops as soon as N entities have been collected, regardless of how many `@iot.nextLink` pages remain.
- **Keycloak token refresh** happens transparently 30 seconds before expiry, with a full re-auth fallback if the refresh token is absent or invalid.
- **Python ≥ 3.11 required** (uses `X | Y` union syntax at runtime via Pydantic).
