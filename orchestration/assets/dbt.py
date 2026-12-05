"""Every dbt model, seed and test, as Dagster assets and asset checks (dagster-dbt)."""

from dagster import AssetExecutionContext
from dagster_dbt import DagsterDbtTranslator, DbtCliResource, dbt_assets

from ..project import dbt_project


class LayerTranslator(DagsterDbtTranslator):
    """Group models by dbt layer (staging, intermediate, marts, presentation), as in the README."""

    def get_asset_spec(self, manifest, unique_id, project):
        spec = super().get_asset_spec(manifest, unique_id, project)
        node = manifest["nodes"].get(unique_id)
        if node is None:  # dbt sources: grouped by the raw assets that load them
            return spec
        if node["resource_type"] == "seed":
            return spec.replace_attributes(group_name="seeds")
        return spec.replace_attributes(group_name=node["fqn"][1])


@dbt_assets(manifest=dbt_project.manifest_path, project=dbt_project, dagster_dbt_translator=LayerTranslator())
def dbt_models(context: AssetExecutionContext, dbt: DbtCliResource):
    """`dbt build`: models and their tests in dependency order. A failing test stops the
    models downstream of it, so a bad month never reaches the presentation tables."""
    yield from dbt.cli(["build"], context=context).stream()
