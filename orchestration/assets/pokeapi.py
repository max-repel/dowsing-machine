"""PokeAPI reference data: a full refresh by load_pokeapi.py (dlt), not partitioned."""

from dagster import AssetExecutionContext, MaterializeResult, multi_asset

import load_pokeapi

from .sources import source_specs

POKEAPI_SPECS = source_specs("pokeapi", "pokeapi_raw", "PokeAPI reference data, loaded by load_pokeapi.py")


@multi_asset(specs=POKEAPI_SPECS)
def pokeapi_raw(context: AssetExecutionContext):
    """Reload every PokeAPI endpoint (~8 min). New Pokémon, forms and items, e.g. a new
    regulation's Megas, reach the warehouse this way."""
    context.log.info(str(load_pokeapi.run()))
    for spec in POKEAPI_SPECS:
        yield MaterializeResult(asset_key=spec.key)
