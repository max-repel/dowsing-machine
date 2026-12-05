"""Jobs and sensors: notice a new Smogon month, load it, then rebuild and publish."""

import hashlib

from dagster import (
    AssetSelection,
    DagsterRunStatus,
    DefaultSensorStatus,
    RunRequest,
    SensorEvaluationContext,
    SkipReason,
    define_asset_job,
    run_status_sensor,
    sensor,
)

import load_smogon

from .assets.dbt import dbt_models
from .assets.publish import motherduck_presentation
from .assets.smogon import SMOGON_SPECS, monthly

SMOGON_KEYS = {spec.key for spec in SMOGON_SPECS}

load_smogon_month = define_asset_job(
    "load_smogon_month",
    selection=AssetSelection.groups("smogon_raw"),
    partitions_def=monthly,
    description="Load one month (or a range, as a backfill) of Smogon stats.",
)

build_and_publish = define_asset_job(
    "build_and_publish",
    selection=AssetSelection.groups("pokeapi_raw")
    | AssetSelection.assets(dbt_models)
    | AssetSelection.assets(motherduck_presentation),
    description="Refresh PokeAPI, dbt build (models + tests), publish to MotherDuck.",
)


@sensor(job=load_smogon_month, minimum_interval_seconds=6 * 60 * 60, default_status=DefaultSensorStatus.RUNNING)
def new_smogon_files(context: SensorEvaluationContext):
    """Every 6 hours: does Smogon's latest month have files we haven't loaded?

    The run key is a hash of the missing files, so each set of new files is loaded once.
    If Smogon posts a month in several batches, every batch gets its own run; if a run
    fails, the sensor doesn't retry it in a loop (rerun it from the UI after a fix).
    """
    latest = load_smogon.list_months(load_smogon.START_MONTH, None)[-1]
    if latest not in monthly.get_partition_keys():
        return SkipReason(f"{latest} isn't a complete month yet.")

    loaded = load_smogon.loaded_files()
    files = load_smogon.list_chaos_files(latest, load_smogon.FORMATS)
    missing = sorted(load_smogon.file_key(f) for f in files if load_smogon.file_key(f) not in loaded)
    if not missing:
        return SkipReason(f"All {len(files)} files for {latest} are loaded.")

    digest = hashlib.sha1("\n".join(missing).encode()).hexdigest()[:12]
    context.log.info(f"{len(missing)} new files for {latest}, e.g. {missing[0]}")
    return RunRequest(partition_key=latest, run_key=f"{latest}:{digest}")


@run_status_sensor(
    run_status=DagsterRunStatus.SUCCESS,
    request_job=build_and_publish,
    default_status=DefaultSensorStatus.RUNNING,
)
def rebuild_after_smogon_load(context):
    """After any successful run that loaded Smogon data (the sensor's, a manual month or a
    backfill), rebuild everything downstream and publish, unless that run already did."""
    run = context.dagster_run
    # A whole-job run has no asset_selection (it's only set for hand-picked subsets).
    selection = set(run.asset_selection or ())
    if run.job_name != load_smogon_month.name and not selection & SMOGON_KEYS:
        return SkipReason("The run didn't load Smogon data.")
    if motherduck_presentation.key in selection:
        return SkipReason("The run already rebuilt and published.")
    return RunRequest(run_key=context.dagster_run.run_id)
