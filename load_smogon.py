"""Load Smogon's monthly usage stats (chaos JSON) into DuckDB with dlt.

Source: https://www.smogon.com/stats/<YYYY-MM>/chaos/<format>-<cutoff>.json
Each file covers one format (e.g. gen9ou) at one rating cutoff (0, 1500, 1630/1695,
1760/1825) for one month.

Design choices:
- Raw names are kept exactly as Smogon writes them ("Landorus-Therian", "choicescarf").
  Matching to PokeAPI IDs happens later in dbt, so fixing a name mapping never
  requires downloading anything again.
- Raw counts/weights only. Percentages are computed in dbt.
- Incremental by file: a published month never changes, so the pipeline remembers
  which files it has loaded (in dlt state) and only downloads new ones. The state is
  saved only when a run succeeds, so a failed run is simply retried next time.
- Smogon's dicts with data-dependent keys ({"intimidate": 123.4, ...}) are turned
  into rows, one table per section, all keyed by (month, format, cutoff, pokemon).

Usage:
    python load_smogon.py                                # every month since START_MONTH
    python load_smogon.py --start 2025-10 --end 2025-10  # one month, for quick tests
    python load_smogon.py --start 2026-03 --end 2026-03 --formats gen9ou  # one format (CI sample)

Writes to dowsing_machine.duckdb, or to $DOWSING_DB_PATH if set (CI uses its own file).
"""

import argparse
import os
import re
from datetime import date
from typing import Optional

import dlt
import pyarrow as pa
from dlt.sources.helpers import requests

STATS_URL = "https://www.smogon.com/stats/"
START_MONTH = "2022-11"  # first month with Gen 9 stats

# Formats to load, as regexes that must match the whole format name.
FORMATS = [
    r"gen9(ou|ubers|uu|ru|nu|pu|zu|lc)",
    # VGC regulations, excluding best-of-3 duplicates. From 2026-04 official VGC is played
    # in Pokémon Champions (gen9championsvgc2026regma, ...): the old gen9vgc formats end 2026-06.
    r"gen9(champions)?vgc20\d\d[a-z0-9]*?(?<!bo3)",
    # The most played old generation. Its files go back to 2015-03, before START_MONTH: load the
    # older months once with --start 2015-03 --end 2022-10 --formats gen3ou. (gen3oubeta, 2014-11
    # to 2015-03, is left out: few battles, and it overlaps gen3ou.)
    r"gen3ou",
]

# Only plain monthly folders. Smogon also has special ones such as 2020-11-H1 and
# 2023-09-DLC1 (half months, post-DLC splits), which would double-count battles.
MONTH_LINK = re.compile(r'href="(\d{4}-\d{2})/"')
FILE_LINK = re.compile(r'href="([a-z0-9]+)-(\d+)\.json"')

# chaos JSON section -> (table name, column for the dict key, column for the value)
WEIGHTED_SECTIONS = {
    "Abilities": ("smogon_abilities", "ability", "weight"),
    "Items": ("smogon_items", "item", "weight"),
    "Moves": ("smogon_moves", "move", "weight"),
    "Tera Types": ("smogon_tera_types", "tera_type", "weight"),
    "Spreads": ("smogon_spreads", "spread", "weight"),  # "Jolly:0/252/0/0/4/252"
    "Teammates": ("smogon_teammates", "teammate", "weight"),
}


def list_months(start: str, end: Optional[str]) -> list[str]:
    html = requests.get(STATS_URL).text
    months = sorted(set(MONTH_LINK.findall(html)))
    return [m for m in months if m >= start and (end is None or m <= end)]


def list_all_chaos_files(month: str) -> list[dict]:
    """Every chaos file Smogon has for a month, in any format (empty if the month doesn't exist)."""
    url = f"{STATS_URL}{month}/chaos/"
    try:
        html = requests.get(url).text
    except requests.HTTPError as error:
        if error.response is not None and error.response.status_code == 404:
            return []
        raise
    return [
        {"month": month, "format": fmt, "cutoff": int(cutoff), "url": f"{url}{fmt}-{cutoff}.json"}
        for fmt, cutoff in FILE_LINK.findall(html)
    ]


def matches(fmt: str, format_patterns: list[str]) -> bool:
    return any(re.fullmatch(p, fmt) for p in format_patterns)


def list_chaos_files(month: str, format_patterns: list[str]) -> list[dict]:
    return [f for f in list_all_chaos_files(month) if matches(f["format"], format_patterns)]


def file_key(file: dict) -> str:
    """How a file is remembered in dlt state, e.g. '2026-11/gen9ou-1695'."""
    return f"{file['month']}/{file['format']}-{file['cutoff']}"


@dlt.resource(name="chaos_files", selected=False)
def chaos_files(start_month: str, end_month: Optional[str], format_patterns: list[str]):
    """Yield every matching chaos file that hasn't been loaded yet."""
    state = dlt.current.resource_state()
    loaded = set(state.setdefault("loaded_files", []))

    for month in list_months(start_month, end_month):
        for file in list_chaos_files(month, format_patterns):
            key = file_key(file)
            if key in loaded:
                continue
            yield file
            # Saved to state only when the whole run is loaded successfully.
            state["loaded_files"].append(key)


def parse_check(value) -> tuple:
    """Return (n, p, d) for one Checks and Counters entry.

    n = matchups between the two Pokémon (rating-weighted above cutoff 0)
    p = share of those where the counter KO'd the Pokémon or forced it out
    d = standard deviation of p (Smogon ranks counters by p - 4d)

    Smogon stored this as a list [n, p, d] until 2026-02 and as a dict
    {"n": ..., "p": ..., "d": ...} from 2026-03 on.
    """
    if isinstance(value, dict):
        return value["n"], value["p"], value["d"]
    n, p, d = value
    return n, p, d


def to_arrow(file: dict, columns: dict) -> pa.Table:
    """Build an Arrow table from column lists, adding the file's month/format/cutoff."""
    n = len(next(iter(columns.values())))
    month = date.fromisoformat(f"{file['month']}-01")
    return pa.table(
        {
            "month": pa.array([month] * n, pa.date32()),
            "format": pa.array([file["format"]] * n, pa.string()),
            "cutoff": pa.array([file["cutoff"]] * n, pa.int32()),
            **columns,
        }
    )


@dlt.transformer(write_disposition="append", parallelized=True)
def chaos_stats(file: dict):
    """Download one chaos file and turn it into Arrow tables, one per smogon_* table.

    One file is ~500k rows (mostly spreads and teammates). Arrow tables go straight
    to Parquet, skipping dlt's row-by-row normalization of Python dicts, which was
    far too slow at this size.
    """
    data = requests.get(file["url"]).json()
    info = data["info"]

    yield dlt.mark.with_table_name(
        to_arrow(
            file,
            {
                "num_battles": pa.array([info["number of battles"]], pa.int64()),
                "cutoff_deviation": pa.array([info.get("cutoff deviation")], pa.float64()),
                "team_type": pa.array([info.get("team type")], pa.string()),
                "source_url": pa.array([file["url"]], pa.string()),
            },
        ),
        "smogon_formats",
    )

    usage = {c: [] for c in ["pokemon", "raw_count", "usage", "players", "gxe_top", "gxe_99", "gxe_95"]}
    sections = {table: ([], [], []) for table, _, _ in WEIGHTED_SECTIONS.values()}  # pokemon, name, weight
    checks = ([], [], [], [], [])  # pokemon, counter, n, p, d (see parse_check)

    for pokemon, stats in data["data"].items():
        ceiling = stats.get("Viability Ceiling") or [None] * 4
        for col, value in zip(usage, [pokemon, stats.get("Raw count"), stats.get("usage"), *ceiling]):
            usage[col].append(value)

        for section, (table, _, _) in WEIGHTED_SECTIONS.items():
            pokemons, names, weights = sections[table]
            for name, weight in (stats.get(section) or {}).items():
                pokemons.append(pokemon)
                names.append(name)
                weights.append(weight)

        for counter, value in (stats.get("Checks and Counters") or {}).items():
            for col, v in zip(checks, [pokemon, counter, *parse_check(value)]):
                col.append(v)

    yield dlt.mark.with_table_name(
        to_arrow(
            file,
            {
                "pokemon": pa.array(usage["pokemon"], pa.string()),
                "raw_count": pa.array(usage["raw_count"], pa.int64()),
                "usage": pa.array(usage["usage"], pa.float64()),  # weighted share of teams, 0-1
                "viability_players": pa.array(usage["players"], pa.int64()),
                "viability_gxe_top": pa.array(usage["gxe_top"], pa.int32()),
                "viability_gxe_99": pa.array(usage["gxe_99"], pa.int32()),
                "viability_gxe_95": pa.array(usage["gxe_95"], pa.int32()),
            },
        ),
        "smogon_usage",
    )

    for table, key_col, value_col in WEIGHTED_SECTIONS.values():
        pokemons, names, weights = sections[table]
        if pokemons:
            yield dlt.mark.with_table_name(
                to_arrow(
                    file,
                    {
                        "pokemon": pa.array(pokemons, pa.string()),
                        key_col: pa.array(names, pa.string()),
                        value_col: pa.array(weights, pa.float64()),
                    },
                ),
                table,
            )

    if checks[0]:
        pokemons, counters, matchups, rates, std_devs = checks
        yield dlt.mark.with_table_name(
            to_arrow(
                file,
                {
                    "pokemon": pa.array(pokemons, pa.string()),
                    "counter": pa.array(counters, pa.string()),
                    "matchups": pa.array(matchups, pa.float64()),
                    "ko_or_switch_rate": pa.array(rates, pa.float64()),
                    "std_dev": pa.array(std_devs, pa.float64()),
                },
            ),
            "smogon_checks_counters",
        )


@dlt.source(name="smogon")
def smogon_source(start_month: str = START_MONTH, end_month: Optional[str] = None, formats: Optional[list[str]] = None):
    return chaos_files(start_month, end_month, formats or FORMATS) | chaos_stats


def make_pipeline() -> dlt.Pipeline:
    return dlt.pipeline(
        pipeline_name="smogon",
        destination=dlt.destinations.duckdb(os.environ.get("DOWSING_DB_PATH", "dowsing_machine.duckdb")),
        dataset_name="smogon_raw",
        progress="log",
    )


def run(start: str = START_MONTH, end: Optional[str] = None, formats: Optional[list[str]] = None):
    """Load every matching file from start to end (inclusive) that isn't loaded yet."""
    return make_pipeline().run(smogon_source(start, end, formats))


def loaded_files() -> set[str]:
    """Keys of the files already loaded, from the pipeline's local dlt state (no database access)."""
    state = make_pipeline().state
    resource = state.get("sources", {}).get("smogon", {}).get("resources", {}).get("chaos_files", {})
    return set(resource.get("loaded_files", []))


def previous_month(month: str) -> str:
    year, mon = map(int, month.split("-"))
    return f"{year - 1}-12" if mon == 1 else f"{year}-{mon - 1:02d}"


# Names that look like something FORMATS might want: a Gen 9 tier or VGC format.
LOOKS_RELEVANT = r"gen9[a-z0-9]*(vgc[a-z0-9]*|ou|ubers|uu|ru|nu|pu|zu|lc)(?<!bo3)"


def new_unmatched_formats(month: str, format_patterns: Optional[list[str]] = None) -> list[str]:
    """Gen 9 tier/VGC-looking formats that first appear this month and that FORMATS doesn't load.

    A new regulation, tier or renamed format would otherwise be skipped silently. Formats left
    out on purpose (Doubles OU, Monotype, ...) exist every month, so comparing with the previous
    month keeps them quiet, and LOOKS_RELEVANT ignores the monthly rotating Other Metagames.
    """
    patterns = format_patterns or FORMATS
    this = {f["format"] for f in list_all_chaos_files(month)}
    before = {f["format"] for f in list_all_chaos_files(previous_month(month))}
    return sorted(
        f for f in this - before if re.fullmatch(LOOKS_RELEVANT, f) and not matches(f, patterns)
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", default=START_MONTH, help="first month, YYYY-MM")
    parser.add_argument("--end", default=None, help="last month, YYYY-MM (default: latest)")
    parser.add_argument(
        "--formats", nargs="+", default=None,
        help="format regexes matching the whole name, e.g. gen9ou (default: FORMATS)",
    )
    args = parser.parse_args()

    print(run(args.start, args.end, args.formats))
