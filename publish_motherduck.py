"""Copy the app's tables (dbt's `presentation` schema) to MotherDuck, for the hosted app.

The hosted app can't read the local 10 GB warehouse, and only needs the 8 small-ish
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

SOURCE = os.environ.get("DOWSING_DB_PATH", "dowsing_machine.duckdb")

# The rpt tables are stored sorted so DuckDB's zone maps can skip row groups (see the dbt
# models); keep the same order in the copy, or app queries get ~5x slower.
SORT = "format, cutoff, smogon_pokemon, month"
# Tables read another way: the format overview filters by month, not by Pokémon.
# rpt_pokemon (one row per Pokémon, no month/format columns) is copied unsorted.
SORTS = {"rpt_format_usage_monthly": "format, cutoff, month, usage_rank"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--target", default="md:dowsing_machine")
    args = parser.parse_args()

    if args.target.startswith("md:"):
        if not os.environ.get("MOTHERDUCK_TOKEN"):
            raise SystemExit("Set MOTHERDUCK_TOKEN first (see the docstring).")
        db_name = args.target.removeprefix("md:")
        # Connect to the account first, so the database can be created on the first run.
        con = duckdb.connect("md:")
        con.execute(f'create database if not exists "{db_name}"')
        con.execute(f'use "{db_name}"')
    else:
        con = duckdb.connect(args.target)

    con.execute(f"attach '{SOURCE}' as source (read_only)")
    tables = [
        row[0] for row in con.execute(
            "select table_name from duckdb_tables() "
            "where database_name = 'source' and schema_name = 'presentation' order by table_name"
        ).fetchall()
    ]
    if not tables:
        raise SystemExit(f"No presentation tables in {SOURCE}: run dbt build first.")

    con.execute("create schema if not exists presentation")
    for table in tables:
        start = time.perf_counter()
        order = f" order by {SORTS.get(table, SORT)}" if table in SORTS or table.startswith("rpt_pokemon_") else ""
        con.execute(
            f"create or replace table presentation.{table} as "
            f"select * from source.presentation.{table}{order}"
        )
        rows = con.execute(f"select count(*) from presentation.{table}").fetchone()[0]
        print(f"{table}: {rows:,} rows in {time.perf_counter() - start:.0f} s", flush=True)

    con.execute("detach source")
    print(f"Done: {len(tables)} tables in {args.target}")


if __name__ == "__main__":
    main()
