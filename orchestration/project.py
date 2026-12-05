"""Paths and settings shared by every asset."""

import os
import shutil
import sys
from pathlib import Path

from dagster_dbt import DbtProject

ROOT = Path(__file__).resolve().parent.parent

# Loaders, dbt and the publisher all read DOWSING_DB_PATH. Make it absolute here, so they
# agree on one file no matter which folder each of them runs from (dbt runs in dowsing_mchn/).
os.environ.setdefault("DOWSING_DB_PATH", str(ROOT / "dowsing_machine.duckdb"))

# Where the publish asset copies the app's tables: MotherDuck by default, or a local
# .duckdb file for test runs (DOWSING_PUBLISH_TARGET=ci/publish.duckdb).
PUBLISH_TARGET = os.environ.get("DOWSING_PUBLISH_TARGET", "md:dowsing_machine")

dbt_project = DbtProject(
    project_dir=ROOT / "dowsing_mchn",
    profiles_dir=ROOT / "dowsing_mchn",
    # The venv's dbt, even when the venv isn't activated.
    dbt_executable=shutil.which("dbt", path=str(Path(sys.executable).parent)) or "dbt",
)
# `dagster dev` re-parses the dbt project on start, so model changes show up in the UI.
dbt_project.prepare_if_dev()
if not dbt_project.manifest_path.exists():
    # Other entry points (`dagster asset materialize`, tests) need a manifest too.
    dbt_project.preparer.prepare(dbt_project)
