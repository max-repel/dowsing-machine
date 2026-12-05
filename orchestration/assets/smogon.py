"""Smogon usage stats: one partition per month, loaded by load_smogon.py (dlt)."""

from dagster import (
    AssetExecutionContext,
    BackfillPolicy,
    Failure,
    MaterializeResult,
    MetadataValue,
    MonthlyPartitionsDefinition,
    multi_asset,
)

import load_smogon

from .sources import source_specs

# A month's partition exists once the month is over (2026-11 from 2026-12-01), which is
# also when Smogon starts posting its stats.
monthly = MonthlyPartitionsDefinition(start_date=load_smogon.START_MONTH, fmt="%Y-%m")

SMOGON_SPECS = source_specs("smogon", "smogon_raw", "Smogon chaos stats, loaded by load_smogon.py")


@multi_asset(
    specs=SMOGON_SPECS,
    partitions_def=monthly,
    # A backfill of many months runs as one dlt run (start..end), not one run per month.
    backfill_policy=BackfillPolicy.single_run(),
)
def smogon_raw(context: AssetExecutionContext):
    """Load every chaos file of the selected month(s) that isn't loaded yet.

    dlt remembers loaded files, so rerunning a month only adds files Smogon posted since
    (it never duplicates rows). A month with no files on Smogon fails: not posted yet.
    """
    start, end = context.partition_key_range.start, context.partition_key_range.end
    months = [m for m in load_smogon.list_months(start, end)]
    if not months:
        raise Failure(f"Smogon has no stats folder for {start}..{end} yet.")

    already_loaded = load_smogon.loaded_files()
    pipeline = load_smogon.make_pipeline()
    load_info = pipeline.run(load_smogon.smogon_source(start, end))
    context.log.info(str(load_info))
    new_files = sorted(load_smogon.loaded_files() - already_loaded)

    normalize = pipeline.last_trace.last_normalize_info if pipeline.last_trace else None
    row_counts = dict(normalize.row_counts) if normalize else {}

    # A new tier or regulation whose name FORMATS doesn't match would be skipped silently.
    unmatched = {month: load_smogon.new_unmatched_formats(month) for month in months}
    unmatched = {month: formats for month, formats in unmatched.items() if formats}
    for month, formats in unmatched.items():
        context.log.warning(
            f"{month}: new Gen 9 formats not in FORMATS (not loaded): {', '.join(formats)}. "
            "Add them to FORMATS in load_smogon.py if they should be."
        )

    shared = {
        "months": MetadataValue.text(", ".join(months)),
        "files_loaded": MetadataValue.int(len(new_files)),
        "new_unmatched_formats": MetadataValue.json(unmatched),
    }
    for spec in SMOGON_SPECS:
        table = spec.key.path[-1]
        yield MaterializeResult(
            asset_key=spec.key,
            metadata={**shared, "rows_loaded": MetadataValue.int(row_counts.get(table, 0))},
        )
