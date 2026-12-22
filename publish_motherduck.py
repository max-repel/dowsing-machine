"""Copy the app's tables (dbt's `presentation` schema) to MotherDuck, for the hosted app.

The hosted app can't read the local 10 GB warehouse, and only needs the 13 small-ish
`presentation` tables (~1 GB), so this copies just those. Idempotent: every table is
`create or replace`d, so rerun it after each `dbt build` to refresh the hosted data.

Run from the repo root, with a MotherDuck token in the environment (never in code):
    $env:MOTHERDUCK_TOKEN = "..."   # PowerShell
    .venv/Scripts/python.exe publish_motherduck.py

Options:
    --target md:other_db      a different MotherDuck database (default md:dowsing_machine)
    --target test.duckdb      a local file instead, to test the script without MotherDuck
"""

import argparse
import os
import time

import duckdb

# The rpt tables are stored sorted so DuckDB's zone maps can skip row groups (see the dbt
# models); keep the same order in the copy, or app queries get ~5x slower.
SORT = "format, cutoff, smogon_pokemon, month"
# Tables read another way: the format overview filters by month, not by Pokémon.
# rpt_pokemon (one row per Pokémon, no month/format columns) is copied unsorted.
SORTS = {
    "rpt_format_usage_monthly": "format, cutoff, month, usage_rank",
    "rpt_pokemon_generations": "smogon_pokemon, generation_id",
}


DEFAULT_TARGET = "md:dowsing_machine"


def publish(target: str = DEFAULT_TARGET, source: str | None = None) -> dict[str, int]:
    """Copy every presentation table from source (default: the warehouse) to target.

    Returns rows per table."""
    source = source or os.environ.get("DOWSING_DB_PATH", "dowsing_machine.duckdb")
    if target.startswith("md:"):
        if not os.environ.get("MOTHERDUCK_TOKEN"):
            raise RuntimeError("Set MOTHERDUCK_TOKEN first (see the docstring).")
        db_name = target.removeprefix("md:")
        # Connect to the account first, so the database can be created on the first run.
        con = duckdb.connect("md:")
        con.execute(f'create database if not exists "{db_name}"')
        con.execute(f'use "{db_name}"')
    else:
        con = duckdb.connect(target)

    con.execute(f"attach '{source}' as source (read_only)")
    tables = [
        row[0] for row in con.execute(
            "select table_name from duckdb_tables() "
            "where database_name = 'source' and schema_name = 'presentation' order by table_name"
        ).fetchall()
    ]
    if not tables:
        raise RuntimeError(f"No presentation tables in {source}: run dbt build first.")

    con.execute("create schema if not exists presentation")
    row_counts = {}
    for table in tables:
        start = time.perf_counter()
        order = f" order by {SORTS.get(table, SORT)}" if table in SORTS or table.startswith("rpt_pokemon_") else ""
        con.execute(
            f"create or replace table presentation.{table} as "
            f"select * from source.presentation.{table}{order}"
        )
        row_counts[table] = con.execute(f"select count(*) from presentation.{table}").fetchone()[0]
        print(f"{table}: {row_counts[table]:,} rows in {time.perf_counter() - start:.0f} s", flush=True)

    con.execute("detach source")
    con.close()
    print(f"Done: {len(tables)} tables in {target}")
    return row_counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--target", default=DEFAULT_TARGET)
    args = parser.parse_args()
    try:
        publish(args.target)
    except RuntimeError as error:
        raise SystemExit(str(error))


if __name__ == "__main__":
    main()
