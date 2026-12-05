"""Copy the presentation tables to MotherDuck for the hosted app (publish_motherduck.py)."""

from dagster import AssetExecutionContext, MaterializeResult, MetadataValue, asset

import publish_motherduck

from ..project import PUBLISH_TARGET
from .dbt import dbt_models

PRESENTATION_KEYS = [key for key in dbt_models.keys if key.path[-1].startswith("rpt_")]


@asset(key=["motherduck", "presentation"], deps=PRESENTATION_KEYS, group_name="publish")
def motherduck_presentation(context: AssetExecutionContext) -> MaterializeResult:
    """Replace the hosted app's tables. Runs only after dbt build succeeds, so the app keeps
    last month's data if anything upstream fails. Needs MOTHERDUCK_TOKEN (e.g. in .env)."""
    context.log.info(f"Publishing to {PUBLISH_TARGET}")
    row_counts = publish_motherduck.publish(PUBLISH_TARGET)
    return MaterializeResult(
        metadata={
            "target": MetadataValue.text(PUBLISH_TARGET),
            "row_counts": MetadataValue.json(row_counts),
            "total_rows": MetadataValue.int(sum(row_counts.values())),
        }
    )
