"""Everything Dagster loads: `dagster dev -m orchestration.definitions`."""

from dagster import Definitions
from dagster_dbt import DbtCliResource

from .assets.dbt import dbt_models
from .assets.pokeapi import pokeapi_raw
from .assets.publish import motherduck_presentation
from .assets.smogon import smogon_raw
from .project import dbt_project
from .sensors import build_and_publish, load_smogon_month, new_smogon_files, rebuild_after_smogon_load

defs = Definitions(
    assets=[smogon_raw, pokeapi_raw, dbt_models, motherduck_presentation],
    jobs=[load_smogon_month, build_and_publish],
    sensors=[new_smogon_files, rebuild_after_smogon_load],
    resources={"dbt": DbtCliResource(project_dir=dbt_project)},
)
