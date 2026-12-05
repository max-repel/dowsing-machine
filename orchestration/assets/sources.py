"""Raw tables as Dagster assets, named after the dbt sources that read them.

dagster-dbt calls a dbt source `[source_name, table]` (e.g. smogon/smogon_usage), so using
the same keys here connects the loaders to the dbt models in one lineage graph. The table
lists come from dbt's manifest, so `_*__sources.yml` stays the only place they're written.
"""

import json

from dagster import AssetKey, AssetSpec

from ..project import dbt_project


def source_specs(source_name: str, group_name: str, description: str) -> list[AssetSpec]:
    manifest = json.loads(dbt_project.manifest_path.read_text(encoding="utf-8"))
    return [
        AssetSpec(
            AssetKey([source_name, source["name"]]),
            group_name=group_name,
            description=source.get("description") or description,
        )
        for source in manifest["sources"].values()
        if source["source_name"] == source_name
    ]
