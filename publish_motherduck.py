"""Copy the app's tables (dbt's `presentation` schema) to MotherDuck, for the hosted app.

The hosted app can't read the local 10 GB warehouse, and only needs the small-ish
`presentation` tables (~1 GB), so this copies just those, and only the ones that changed since
the last publish. Rerun it after each `dbt build` to refresh the hosted data.

How it knows: each table gets a fingerprint (a hash of its rows, columns and sort order), saved
next to the copy in `publish_log.fingerprints`. Same fingerprint = same data = skip.

Run from the repo root, with a MotherDuck token in the environment (never in code):
    $env:MOTHERDUCK_TOKEN = "..."   # PowerShell
    .venv/Scripts/python.exe publish_motherduck.py

Options:
    --all                     copy every table, changed or not
    --target md:other_db      a different MotherDuck database (default md:dowsing_machine)
    --target test.duckdb      a local file instead, to test the script without MotherDuck
"""

import argparse
import hashlib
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
    "rpt_pokemon_traits": "trait, smogon_pokemon",
}


DEFAULT_TARGET = "md:dowsing_machine"


def order_by(table: str) -> str:
    sorted_table = table in SORTS or table.startswith("rpt_pokemon_")
    return f" order by {SORTS.get(table, SORT)}" if sorted_table else ""


def fingerprint(con: duckdb.DuckDBPyConnection, table: str) -> str:
    """Changes when the table's rows, columns or sort order do. Row hashes are summed, so the
    order rows happen to be stored in doesn't matter. DuckDB's hash() can differ between
    versions, so the version is part of it: an upgrade just copies everything once."""
    columns = con.execute(
        "select string_agg(column_name || ' ' || data_type, ', ' order by column_index) from duckdb_columns() "
        "where database_name = 'source' and schema_name = 'presentation' and table_name = ?", [table]
    ).fetchone()[0]
    rows, total = con.execute(f"select count(*), sum(hash(t)) from source.presentation.{table} t").fetchone()
    text = f"{duckdb.__version__}|{columns}|{order_by(table)}|{rows}|{total}"
    return hashlib.sha256(text.encode()).hexdigest()


def publish(target: str = DEFAULT_TARGET, source: str | None = None, copy_all: bool = False) -> dict[str, int]:
    """Copy the presentation tables that changed from source (default: the warehouse) to target.

    Returns rows per table, including the ones that were already up to date."""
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
    # In its own schema, so `presentation` holds only what dbt built.
    con.execute("create schema if not exists publish_log")
    con.execute("create table if not exists publish_log.fingerprints (table_name varchar, fingerprint varchar, published_at timestamp)")
    published = dict(con.execute("select table_name, fingerprint from publish_log.fingerprints").fetchall())
    existing = {
        row[0] for row in con.execute(
            "select table_name from duckdb_tables() where database_name = current_database() and schema_name = 'presentation'"
        ).fetchall()
    }

    row_counts, copied = {}, 0
    for table in tables:
        start = time.perf_counter()
        new = fingerprint(con, table)
        rows = con.execute(f"select count(*) from source.presentation.{table}").fetchone()[0]
        # The row count guards against a copy that was changed by something other than this script.
        if not copy_all and table in existing and published.get(table) == new:
            if con.execute(f"select count(*) from presentation.{table}").fetchone()[0] == rows:
                row_counts[table] = rows
                print(f"{table}: unchanged, skipped", flush=True)
                continue
        # Forget the old fingerprint first: if this stops halfway, the next run copies the table again.
        con.execute("delete from publish_log.fingerprints where table_name = ?", [table])
        con.execute(
            f"create or replace table presentation.{table} as "
            f"select * from source.presentation.{table}{order_by(table)}"
        )
        row_counts[table] = con.execute(f"select count(*) from presentation.{table}").fetchone()[0]
        if row_counts[table] != rows:
            raise RuntimeError(f"{table}: copied {row_counts[table]:,} rows, expected {rows:,}.")
        con.execute("insert into publish_log.fingerprints values (?, ?, now()::timestamp)", [table, new])
        copied += 1
        print(f"{table}: {rows:,} rows in {time.perf_counter() - start:.0f} s", flush=True)

    con.execute("detach source")
    con.close()
    print(f"Done: {copied} of {len(tables)} tables copied to {target}, the rest were up to date")
    return row_counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--target", default=DEFAULT_TARGET)
    parser.add_argument("--all", action="store_true", help="copy every table, changed or not")
    args = parser.parse_args()
    try:
        publish(args.target, copy_all=args.all)
    except RuntimeError as error:
        raise SystemExit(str(error))


if __name__ == "__main__":
    main()
