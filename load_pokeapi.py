"""Load PokeAPI reference data into DuckDB with dlt's rest_api source.

Each endpoint is loaded in two steps:
  1. `<endpoint>_list` pages through /api/v2/<endpoint> to collect every item's URL.
     It is not loaded itself (selected=False).
  2. `<endpoint>` requests each URL and loads the full JSON record.

PokeAPI is small (a few thousand records) and existing records do change
(moveset updates, stat corrections, new `past_*` data), so every run fetches
everything and replaces the tables. Incremental loading by ID can't pick up those
changes, and PokeAPI's IDs have gaps (Pokémon go 1-1025, then forms start at 10001).

Usage:
    python load_pokeapi.py                       # all endpoints
    python load_pokeapi.py pokemon type          # only some, for quick dev runs

Writes to dowsing_machine.duckdb, or to $DOWSING_DB_PATH if set (CI uses its own file).
"""

import os
import sys

import dlt
from dlt.sources.rest_api import rest_api_source

BASE_URL = "https://pokeapi.co/api/v2/"

ENDPOINTS = [
    "pokemon",          # battle-relevant forms (Landorus-Therian, etc.); matches Smogon names
    "pokemon-species",  # generation, legendary/mythical flags, evolution chain link
    "evolution-chain",
    "ability",
    "move",
    "item",
    "type",
    "stat",
    "nature",
    "egg-group",
    "generation",
    "version-group",    # needed to filter learnsets to the current games
]


def endpoint_resources(endpoint: str) -> list:
    """Return the list resource and the detail resource for one endpoint."""
    name = endpoint.replace("-", "_")
    list_name = f"{name}_list"
    return [
        {
            "name": list_name,
            "selected": False,
            "endpoint": {
                "path": endpoint,
                "params": {"limit": 100},
                "data_selector": "results",
                "paginator": {"type": "json_link", "next_url_path": "next"},
            },
        },
        {
            "name": name,
            "primary_key": "id",
            "write_disposition": "replace",
            "parallelized": True,
            "endpoint": {
                # Use the item's full URL: evolution-chain list items have no name.
                "path": f"{{resources.{list_name}.url}}",
                "data_selector": "$",
                "paginator": "single_page",
            },
        },
    ]


def pokeapi_source(endpoints: list = ENDPOINTS):
    unknown = set(endpoints) - set(ENDPOINTS)
    if unknown:
        raise ValueError(f"Unknown endpoints: {sorted(unknown)}. Choose from {ENDPOINTS}")

    return rest_api_source(
        {
            "client": {"base_url": BASE_URL},
            "resources": [r for ep in endpoints for r in endpoint_resources(ep)],
        },
        name="pokeapi",
    )


def run(endpoints: list[str] = ENDPOINTS):
    pipeline = dlt.pipeline(
        pipeline_name="pokeapi",
        destination=dlt.destinations.duckdb(os.environ.get("DOWSING_DB_PATH", "dowsing_machine.duckdb")),
        dataset_name="pokeapi_raw",
        progress="log",
    )
    return pipeline.run(pokeapi_source(endpoints))


if __name__ == "__main__":
    print(run(sys.argv[1:] or ENDPOINTS))
