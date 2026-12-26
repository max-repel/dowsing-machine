"""Dowsing Machine: pick a Pokémon, see how its sets changed month by month; or look at a
whole format's month: who is used most, who is rising and who is falling.

Run from the repo root:
    .venv/Scripts/streamlit.exe run app.py

Reads only the `presentation.rpt_*` tables that dbt builds, through parameterized
queries (no user-written SQL), on a read-only DuckDB connection.
"""

import base64
import html
import os
import re
from urllib.parse import urlencode

import altair as alt
import duckdb
import pandas as pd
import streamlit as st

import scout as sc
import team_builder as tb
import weird_stats as ws

DB_PATH = os.environ.get("DOWSING_DB_PATH", "dowsing_machine.duckdb")

# One entry per presentation table. Every rpt table has the same shape: a month x format
# x cutoff x Pokémon grain, one row per thing (move, item, teammate, ...), a value and a
# precomputed per-month rank. Only the column names differ.
#   value     - the number charted: usage_share everywhere except checks and counters
#   pick      - how to choose which things to chart (and their order). Shares: peak share
#               in the range, so something big for only a few months still shows up.
#               Counters: Smogon's score (rate - 4 std devs) averaged over every month in
#               the range, absent months as 0, so a counter that was strong in one month
#               (or met this Pokémon only a few times) doesn't beat the steady ones.
#   measure   - what that number is, for axis titles and tooltips
#   singular  - one thing, for tooltips
#   image     - column with a picture of each thing (sprite or item icon), if the table has one
#   fill_zero - a picked thing missing in a month where the Pokémon has data means "not
#               used" (0) for shares; for counters it means fewer than 20 matchups, i.e.
#               unknown, so those months are left out instead.
# pick is SQL over in_range's pick_value column (= pick_column); it becomes pick_score.
SHARE = {"value": "usage_share", "pick_column": "usage_share", "pick": "max(pick_value)", "measure": "Share of teams", "fill_zero": True, "image": None}
CATEGORIES = {
    "Moves": {"table": "rpt_pokemon_moves_monthly", "name": "move_name", "rank": "move_rank", "singular": "Move", **SHARE},
    "Items": {"table": "rpt_pokemon_items_monthly", "name": "item_name", "rank": "item_rank", "singular": "Item", **SHARE, "image": "item_sprite_url"},
    "Abilities": {"table": "rpt_pokemon_abilities_monthly", "name": "ability_name", "rank": "ability_rank", "singular": "Ability", **SHARE},
    "Tera types": {"table": "rpt_pokemon_tera_types_monthly", "name": "tera_type", "rank": "tera_rank", "singular": "Tera type", **SHARE},
    "Natures": {"table": "rpt_pokemon_natures_monthly", "name": "nature_name", "rank": "nature_rank", "singular": "Nature", **SHARE},
    "Teammates": {
        "table": "rpt_pokemon_teammates_monthly", "name": "teammate_name", "rank": "teammate_rank", "singular": "Teammate",
        **SHARE, "image": "teammate_sprite_url",
    },
    "Checks and counters": {
        "table": "rpt_pokemon_checks_counters_monthly", "name": "counter_name", "rank": "counter_rank",
        "singular": "Counter", "value": "ko_or_switch_rate",
        "pick_column": "smogon_score", "pick": "sum(pick_value) / (select count(distinct month) from in_range)",
        "measure": "KO or switch rate", "fill_zero": False, "image": "counter_sprite_url",
    },
}
CATEGORY_NOTES = {
    "Moves": "Share of this Pokémon's teams running each move. A set has up to 4 moves, so shares add up to about 400%.",
    "Items": "Share of this Pokémon's teams holding each item.",
    "Abilities": "Share of this Pokémon's teams running each ability.",
    "Tera types": "Share of this Pokémon's teams with each Tera type. Smogon's stats include Tera types from Aug 2024 on.",
    "Natures": "Share of this Pokémon's teams with each nature (Smogon reports full EV spreads; these are summed by nature).",
    "Teammates": "Share of this Pokémon's teams that include each teammate. A team has five partners, so shares add up to about 500%.",
    "Checks and counters": (
        "How often each counter KO'd this Pokémon or forced it to switch out when they met. Ranked like Smogon "
        "does, by that rate minus 4 standard deviations, so counters with many matchups beat lucky small samples. "
        "Smogon only lists pairs with at least 20 matchups; months below that are left out of a line."
    ),
}

# --- Colours --------------------------------------------------------------------------
# Categorical palette, in fixed slot order (blue, orange, aqua, yellow, magenta, green,
# violet, red). Validated for colorblind separation between neighbours; 8 is the cap,
# which is why "top N" stops at 8. Also set in .streamlit/config.toml.
PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
BLUE = PALETTE[0]
# One blue, light to dark, for ordered things (rating cutoffs). It starts at a step that
# still stands out from the white background.
ORDINAL = ["#84b9f3", "#338ced", "#1b64be", "#0e3d7e"]
# Falling and threats; rising uses BLUE's family (see .dm-up and .dm-down in CSS).
RED = "#ec4647"
INK, MUTED, FAINT = "#1d2433", "#5b6577", "#d9dee6"

# Type badge colours (the games' usual palette).
TYPE_COLORS = {
    "normal": "#9fa19f", "fire": "#e62829", "water": "#2980ef", "grass": "#3fa129", "electric": "#fac000",
    "ice": "#3dcef3", "fighting": "#ff8000", "poison": "#9141cb", "ground": "#915121", "flying": "#81b9ef",
    "psychic": "#ef4179", "bug": "#91a119", "rock": "#afa981", "ghost": "#704170", "dragon": "#5060e1",
    "dark": "#624d4e", "steel": "#60a1b8", "fairy": "#ef70ef",
}
STATS = {"hp": "HP", "attack": "Attack", "defense": "Defense", "special_attack": "Sp. Atk", "special_defense": "Sp. Def", "speed": "Speed"}

# A Pokémon below this usage rate appears on so few teams that its shares are noisy.
LOW_USAGE = 0.01
# format -> (title, teaser, address) of the research article about it
ARTICLES = {
    "gen3ou": ("Do top players set the meta?", "Eleven years of Gen 3 OU, and how Registeel took off.",
               "https://max-repel.github.io/dowsing-machine/docs/gen3/"),
    "gen9ou": ("What makes a Pokémon good?", "Stats and types explain only about a quarter of it.",
               "https://max-repel.github.io/dowsing-machine/docs/good-pokemon/"),
}
# Below this many battles in a month, a handful of players decide a format's numbers.
FEW_BATTLES = 1000
# Pokémon on fewer teams than this are left out of the predictability comparison.
READ_MIN_USAGE = 0.03
# ... and so are ones used by fewer players: a "100% predictable" set is often one person's team.
READ_MIN_PLAYERS = 50
# Smogon's usual usage line for a tier: a 50% chance of meeting it at least once in 15 games.
OU_LINE = 0.0452

# Query results are kept this long. They must expire: publishing new data doesn't restart the
# hosted app, so without a limit it keeps serving whatever it read before the publish.
CACHE_TTL = "1h"

CSS = """
<style>
.stApp, .stAppHeader {background: #f6f8fb}
.stMainBlockContainer {max-width: 1320px; padding-top: 4.2rem}
[class*="st-key-card"] {background: #fff; box-shadow: 0 1px 2px rgba(29,36,51,.04), 0 6px 20px rgba(29,36,51,.04)}
.dm-brand {font-family: 'Space Grotesk', sans-serif; font-weight: 700; font-size: 1.7rem; line-height: 1.1}
.dm-tagline {color: #5b6577; font-size: .95rem; margin-top: .15rem}
.dm-eyebrow {text-transform: uppercase; letter-spacing: .07em; font-size: .72rem; font-weight: 600; color: #5b6577}
.dm-h {font-family: 'Space Grotesk', sans-serif; font-weight: 700; font-size: 1.25rem; line-height: 1.2}
.dm-sub {color: #5b6577; font-size: .84rem; line-height: 1.4; margin: .2rem 0 .7rem}
.dm-badge {display: inline-block; padding: 2px 11px; border-radius: 999px; font-size: .78rem; font-weight: 600; margin: 0 4px 4px 0}
.dm-badge.s {padding: 1px 8px; font-size: .7rem; margin: 0}
.dm-up {color: #1757ac; font-weight: 600} .dm-down {color: #c22f30; font-weight: 600} .dm-flat {color: #5b6577}
.dm-num {font-variant-numeric: tabular-nums}
a.dm-link, a.dm-link:hover {color: inherit; text-decoration: none}
a.dm-link:hover .dm-nm {text-decoration: underline}

.dm-hero {display: grid; grid-template-columns: 210px 1fr 320px; gap: 28px; align-items: center; padding: 22px 28px; border-radius: 14px;
  border: 1px solid #e2e7ef}
.dm-hero .art {width: 210px; height: 210px; object-fit: contain}
.dm-name {font-family: 'Space Grotesk', sans-serif; font-weight: 700; font-size: 2.6rem; line-height: 1.05; margin: .1rem 0 .45rem}
.dm-kpis {display: flex; flex-wrap: wrap; gap: 14px 34px; margin-top: 16px}
.dm-kpi b {display: block; font-size: 1.75rem; font-weight: 600; line-height: 1.25}
.dm-kpi span {font-size: .8rem}
.dm-kpi span:not([class]) {color: #5b6577}
.dm-cuts {display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-top: 14px; font-size: .8rem; color: #5b6577}
.dm-cuts a.dm-link {padding: 3px 9px; border-radius: 999px; background: rgba(255,255,255,.65); color: #1d2433}
.dm-cuts a.dm-link:hover {background: #fff}
.dm-cuts a.dm-link.on {background: #1d2433; color: #fff}
.dm-article {margin: 2px 0 6px; padding: 10px 16px; border-radius: 10px; background: #fff; border: 1px solid #e3e7ee; font-size: .88rem}
.dm-stat {display: grid; grid-template-columns: 58px 32px 1fr; gap: 8px; align-items: center; font-size: .82rem; height: 25px}
.dm-track {background: rgba(29,36,51,.08); border-radius: 4px; height: 9px; overflow: hidden}
.dm-track i {display: block; height: 100%; border-radius: 0 4px 4px 0}

.dm-row {display: grid; gap: 10px; align-items: center; min-height: 38px; font-size: .9rem; border-top: 1px solid #eef1f6}
.dm-row:first-child {border-top: 0}
.dm-row img {width: 36px; height: 36px; object-fit: contain}
.dm-row > * {min-width: 0}
.dm-row .dm-r {white-space: nowrap}
.dm-nm {display: block; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap}
.dm-r {text-align: right}
.dm-move {grid-template-columns: minmax(120px, 1.2fr) 74px 1.6fr 48px 72px}
.dm-pick {grid-template-columns: 30px 1fr 48px 64px}
.dm-pick img {width: 28px; height: 28px}
.dm-rank {grid-template-columns: 26px 36px minmax(0, 1.6fr) 1.1fr 50px 92px 46px}
.dm-rank .wide img {width: 88px; height: 24px; display: block}
.dm-mover {grid-template-columns: 36px minmax(0, 1fr) 112px 58px}
.dm-partner {grid-template-columns: 36px 1.1fr 1fr 44px 112px}
.dm-duo {grid-template-columns: 76px 1fr 66px 62px}
.dm-duo .pair {display: flex}
.dm-elite {grid-template-columns: 36px 1.1fr 1.2fr 122px}
.dm-type {grid-template-columns: 76px 1fr 40px 58px; min-height: 30px}
.dm-team {display: grid; grid-template-columns: repeat(6, 1fr); gap: 12px}
.dm-mem {border: 1px solid #e2e7ef; border-radius: 12px; padding: 10px; text-align: center; min-height: 168px}
.dm-mem img {width: 92px; height: 92px; object-fit: contain}
.dm-mem.empty {border-style: dashed; background: #fff; display: flex; align-items: center; justify-content: center; color: #8a93a3; font-size: .84rem}
.dm-sug {display: grid; grid-template-columns: 64px minmax(0, 1fr) 210px; gap: 16px; align-items: center}
.dm-sug img {width: 64px; height: 64px; object-fit: contain}
.dm-sug ul {margin: 4px 0 0; padding-left: 1.1rem; font-size: .86rem; color: #5b6577}
.dm-part {display: grid; grid-template-columns: 66px 1fr; gap: 8px; align-items: center; font-size: .76rem; color: #5b6577; height: 19px}
.dm-hole {grid-template-columns: 36px minmax(0, 1fr) minmax(0, 1.3fr)}
.dm-gen {grid-template-columns: 54px 1fr 48px 60px 50px; min-height: 32px}
.dm-speeds {columns: 2; column-gap: 28px}
.dm-speed {grid-template-columns: 34px 1fr; min-height: 38px; break-inside: avoid}
.dm-read {grid-template-columns: 84px minmax(0, 1.7fr) 1fr 48px 92px; min-height: 42px}
.dm-easy {grid-template-columns: 36px minmax(0, 1fr) 44px 44px 48px 48px}
.dm-scouts {display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 340px), 1fr)); gap: 16px}
.dm-scout {border: 1px solid #e2e7ef; border-radius: 14px; padding: 14px 16px; font-size: .86rem}
.dm-scout .top {display: grid; grid-template-columns: 56px minmax(0, 1fr); gap: 12px; align-items: center; margin-bottom: 8px}
.dm-scout .top img {width: 56px; height: 56px; object-fit: contain}
.dm-fact {display: grid; grid-template-columns: 62px minmax(0, 1fr); gap: 8px; padding: 5px 0; border-top: 1px solid rgba(29,36,51,.08); line-height: 1.45}
.dm-fact > span:first-child {color: #5b6577}
.dm-order {grid-template-columns: 34px minmax(0, 1fr) 48px 76px; min-height: 42px}
.dm-order.mine {background: #f1f5fb}
.dm-answer {grid-template-columns: 36px minmax(0, 1fr) minmax(0, 1.5fr); min-height: 44px}
.dm-vs {display: flex; flex-wrap: wrap; gap: 3px}
.dm-vs span {display: inline-flex; align-items: center; border-radius: 7px; padding: 0 3px; border-bottom: 3px solid #d9dee6}
.dm-vs span.good {border-color: #257de0} .dm-vs span.bad {border-color: #ec4647} .dm-vs span.guess {opacity: .5}
.dm-vs img {width: 28px; height: 28px}
.dm-dumb {position: relative; height: 12px}
.dm-dumb u {position: absolute; top: 5px; height: 2px; background: #c3cbd8}
.dm-dumb i {position: absolute; top: 1px; width: 10px; height: 10px; margin-left: -5px; border-radius: 50%; box-shadow: 0 0 0 2px #fff}
.dm-key {display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin: 0 4px 0 0}

.dm-grid {display: grid; grid-template-columns: repeat(auto-fit, minmax(185px, 1fr)); gap: 12px}
.dm-tile {border: 1px solid #e2e7ef; border-radius: 10px; padding: 11px 14px; background: #fff}
.dm-tile b {display: block; margin: 1px 0 3px}
.dm-podium {display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px}
.dm-pod {display: flex; align-items: center; gap: 12px; padding: 14px 18px; border-radius: 14px; border: 1px solid #e2e7ef}
.dm-pod img {width: 118px; height: 118px; object-fit: contain}
.dm-pod .big {font-size: 1.7rem; font-weight: 600; line-height: 1.2}
/* Gen 3's 64 px pixel art: enlarge by whole numbers with hard edges, or it looks blurry. */
.dm-hero .art[src*="/generation-iii/"] {width: 192px; height: 192px; image-rendering: pixelated}
.dm-pod img[src*="/generation-iii/"] {width: 128px; height: 128px; image-rendering: pixelated}
.dm-mem img[src*="/generation-iii/"] {width: 64px; height: 64px; margin: 14px}
.dm-weird {grid-template-columns: 120px minmax(80px, 1fr) 52px 46px 150px; min-height: 42px}
.dm-weird .mons {display: flex}
.dm-weird .mons img {width: 30px; height: 30px}
.dm-trait {grid-template-columns: 104px minmax(0, 1fr) 150px; min-height: 42px}
.dm-trait.on {background: #f1f5fb}
.dm-verdict {font-size: 1.45rem; font-weight: 600; line-height: 1.3; margin: .15rem 0 .5rem}
/* Small laptops and tablets: fewer sprites, and the verdict under the group instead of beside it. */
@media (max-width: 1250px) {
  .dm-weird {grid-template-columns: 108px minmax(40px, 1fr) 50px 40px 90px} .dm-weird .mons a:nth-child(n+4) {display: none}
  .dm-trait {grid-template-columns: 104px minmax(0, 1fr); row-gap: 0; padding: 5px 0} .dm-trait .dm-r {grid-column: 2; text-align: left}
}
@media (min-width: 901px) and (max-width: 1250px) {
  .dm-answer {grid-template-columns: 36px minmax(0, 1fr) 186px} .dm-vs span {padding: 0 2px} .dm-vs img {width: 24px; height: 24px}
}
@media (max-width: 900px) {
  .dm-weird {grid-template-columns: 108px 1fr 50px 42px} .dm-weird .mons {display: none}
  .dm-hero, .dm-podium {grid-template-columns: 1fr} .dm-hero {justify-items: start; padding: 18px} .dm-hero > div {width: 100%}
  .dm-hero .art {width: 140px; height: 140px} .dm-pod img {width: 80px; height: 80px}
  .dm-hero .art[src*="/generation-iii/"] {width: 128px; height: 128px} .dm-pod img[src*="/generation-iii/"] {width: 64px; height: 64px}
  .dm-read {grid-template-columns: 74px minmax(0, 1fr) 48px} .dm-read .wide, .dm-easy .wide {display: none}
  .dm-easy {grid-template-columns: 36px minmax(0, 1fr) 52px}
  .dm-rank {grid-template-columns: 22px 34px 1fr 50px 46px} .dm-rank .wide, .dm-move .wide, .dm-partner .wide {display: none}
  .dm-move {grid-template-columns: 1fr 74px 48px 72px} .dm-partner {grid-template-columns: 36px 1fr 44px 112px} .dm-speeds {columns: 1}
  .dm-team {grid-template-columns: repeat(3, 1fr)} .dm-sug {grid-template-columns: 48px 1fr} .dm-sug .parts {display: none} .dm-sug img {width: 48px; height: 48px}
  .dm-elite {grid-template-columns: 36px 1fr 122px} .dm-elite .dm-dumb {display: none}
}
</style>
"""


def pretty(name: str) -> str:
    """PokeAPI slugs to display names: 'extreme-speed' -> 'Extreme Speed'."""
    return " ".join(part.capitalize() for part in name.split("-"))


def showdown_id(name: str) -> str:
    """Same rule as the dbt to_showdown_id() macro: lowercase alphanumerics only."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


def format_label(fmt: str) -> str:
    """'gen9ou' -> 'Gen 9 OU', 'gen9vgc2025regg' -> 'Gen 9 VGC 2025 Reg G',
    'gen9championsvgc2026regmc' -> 'Champions VGC 2026 Reg M-C' (Pokémon Champions)."""
    gen, rest = re.fullmatch(r"gen(\d+)(.*)", fmt).groups()
    game = f"Gen {gen}"
    if rest.startswith("champions"):
        rest, game = rest.removeprefix("champions"), "Champions"
    vgc = re.fullmatch(r"vgc(\d{4})(?:reg(?:ulation)?([a-z]+)|series(\d))", rest)
    if vgc:
        year, reg, series = vgc.groups()
        return f"{game} VGC {year} " + (f"Reg {'-'.join(reg.upper())}" if reg else f"Series {series}")
    return f"{game} {rest.capitalize() if rest == 'ubers' else rest.upper()}"


def generation_of(fmt: str) -> int:
    """'gen3ou' -> 3. Types, stats, the type chart and team roles all depend on it."""
    return int(re.match(r"gen(\d+)", fmt).group(1))


def start_at(key: str, options, *wanted) -> str:
    """Give a widget its first value: the first of `wanted` that is a valid option. Returns the key.

    The URL follows every choice, so it can't also be a widget's `index` or `default`: Streamlit would see
    the changed default as a new widget and drop the next click. Instead, each widget has a fixed key and
    reads the URL only when it first appears, or when its value stops being an option (a new format).
    """
    options = list(options)
    if st.session_state.get(key) not in options:
        st.session_state[key] = next((w for w in wanted if w in options), options[0])
    return key


def badge_style(type_name: str) -> str:
    """Type colour with whichever text colour reads on it: dark on light badges (Electric, Ice...)."""
    color = TYPE_COLORS.get(type_name, "#888888")
    r, g, b = (int(color[i : i + 2], 16) for i in (1, 3, 5))
    return f"background:{color};color:{INK if 0.299 * r + 0.587 * g + 0.114 * b > 150 else '#ffffff'}"


def type_badges(types) -> str:
    return "".join(f'<span class="dm-badge" style="{badge_style(t)}">{t.capitalize()}</span>' for t in types if isinstance(t, str))


def cutoff_words(cutoff: int) -> str:
    return "all players" if cutoff == 0 else f"rating cutoff {cutoff}"


def pp(change: float) -> str:
    """A change in share as percentage points: 0.012 -> '+1.2 pp' (no sign when it rounds to 0)."""
    return "0.0 pp" if abs(change) < 0.0005 else f"{change * 100:+.1f} pp"


# --- Data access ----------------------------------------------------------------------

@st.cache_resource
def connection() -> duckdb.DuckDBPyConnection:
    if DB_PATH.startswith("md:"):
        # Hosted: the tables live in MotherDuck (copied by publish_motherduck.py) and the
        # token comes from MOTHERDUCK_TOKEN in the environment (Streamlit secrets). Access
        # is limited by the token itself; DuckDB's read_only flag is for local files.
        return duckdb.connect(DB_PATH)
    # Local file, read-only: the app never writes, and DuckDB allows any number of
    # read-only connections, so the app doesn't block (or get blocked by) other readers.
    return duckdb.connect(DB_PATH, read_only=True)


# PokeAPI links its images on raw.githubusercontent.com, which isn't meant for serving websites:
# it answers "503 busy" to some requests, leaving gaps on the page. jsDelivr is a CDN that
# mirrors the same GitHub repo (https://www.jsdelivr.com/github), so load them from there.
IMAGE_HOSTS = (
    r"^https://raw\.githubusercontent\.com/PokeAPI/sprites/master/",
    "https://cdn.jsdelivr.net/gh/PokeAPI/sprites@master/",
)


def query(sql: str, params: list) -> pd.DataFrame:
    # A cursor per query: Streamlit serves each browser session on its own thread, and a
    # DuckDB connection object shouldn't be shared across threads, while cursors can.
    df = connection().cursor().execute(sql, params).df()
    for col in df.columns:
        if col.endswith("_url") or col.startswith("image"):
            df[col] = df[col].replace(*IMAGE_HOSTS, regex=True)
    return df


@st.cache_data(ttl=CACHE_TTL)
def formats() -> pd.DataFrame:
    # The abilities table is the smallest per-Pokémon rpt table and has a row for every
    # Pokémon seen (a Pokémon's weight is the sum of its ability weights), so it is the
    # cheapest place to read "what exists".
    return query(
        """
        select format, list(distinct cutoff order by cutoff) as cutoffs,
               count(distinct month) as months, max(month) as last_month
        from presentation.rpt_pokemon_abilities_monthly
        group by format
        order by last_month desc, months desc, format
        """,
        [],
    )


@st.cache_data(ttl=CACHE_TTL)
def pokemon_options(fmt: str, cutoff: int) -> pd.DataFrame:
    df = query(
        """
        select smogon_pokemon, any_value(pokemon_name) as pokemon_name,
               max(pokemon_usage_rate) as peak_usage, count(distinct month) as months
        from presentation.rpt_pokemon_abilities_monthly
        where format = ? and cutoff = ?
        group by smogon_pokemon
        order by peak_usage desc
        """,
        [fmt, cutoff],
    )
    # Labels: most Pokémon have a unique PokeAPI name, but all 17 Arceus types map to
    # 'arceus'. For those, take the form from the Showdown ID ('arceusfire' -> Fire).
    dupes = df["pokemon_name"].duplicated(keep=False)

    def label(row) -> str:
        base = pretty(row.pokemon_name)
        if dupes[row.Index]:
            form = row.smogon_pokemon.removeprefix(showdown_id(row.pokemon_name))
            return f"{base}-{form.capitalize()}" if form else base
        return base

    df["label"] = [label(r) for r in df.itertuples()]
    return df


@st.cache_data(ttl=CACHE_TTL)
def pokemon_info(mon: str, generation: int) -> dict:
    """Display name, with images, types and base stats as they were in that generation."""
    df = query(
        """
        select p.* replace (
            g.type_1 as type_1, g.type_2 as type_2, g.hp as hp, g.attack as attack, g.defense as defense,
            g.special_attack as special_attack, g.special_defense as special_defense, g.speed as speed,
            g.base_stat_total as base_stat_total, g.sprite_url as sprite_url, g.artwork_url as artwork_url
        )
        from presentation.rpt_pokemon p join presentation.rpt_pokemon_generations g using (smogon_pokemon)
        where p.smogon_pokemon = ? and g.generation_id = ?
        """,
        [mon, generation],
    )
    return df.iloc[0].to_dict() if not df.empty else {}


@st.cache_data(ttl=CACHE_TTL)
def months_for(fmt: str, cutoff: int) -> list:
    df = query(
        """
        select distinct month from presentation.rpt_format_usage_monthly
        where format = ? and cutoff = ? order by month
        """,
        [fmt, cutoff],
    )
    return list(df["month"])


@st.cache_data(ttl=CACHE_TTL)
def usage_by_cutoff(fmt: str, mon: str) -> pd.DataFrame:
    """The Pokémon's usage and rank in every month, at every rating cutoff of the format."""
    return query(
        """
        select month, cutoff, usage_rate, usage_rank
        from presentation.rpt_format_usage_monthly
        where format = ? and smogon_pokemon = ?
        order by cutoff, month
        """,
        [fmt, mon],
    )


def with_pretty_names(df: pd.DataFrame) -> pd.DataFrame:
    df["display_name"] = df["display_name"].map(pretty)
    return df


@st.cache_data(ttl=CACHE_TTL)
def format_month(fmt: str, cutoff: int, month) -> pd.DataFrame:
    """Every Pokémon used in one month of a format, most used first."""
    return with_pretty_names(query(
        """
        select * from presentation.rpt_format_usage_monthly
        where format = ? and cutoff = ? and month = ?
        order by usage_rank
        """,
        [fmt, cutoff, month],
    ))


@st.cache_data(ttl=CACHE_TTL)
def format_history(fmt: str, cutoff: int, start, end, mons: tuple) -> pd.DataFrame:
    """Monthly usage of the given Pokémon over a range of months."""
    return with_pretty_names(query(
        """
        select month, smogon_pokemon, display_name, usage_rate, usage_rank
        from presentation.rpt_format_usage_monthly
        where format = ? and cutoff = ? and month between ? and ?
          and list_contains(?, smogon_pokemon)
        """,
        [fmt, cutoff, start, end, list(mons)],
    ))


@st.cache_data(ttl=CACHE_TTL)
def category_history(category: str, fmt: str, cutoff: int, mon: str, start, end, top_n: int) -> pd.DataFrame:
    """Every month of history, within the range, for the N things with the highest peak
    share that were in the top N in at least one month of it.

    Filtering to "top N in each month" would hide anything that was big for a while but
    never at the top in the latest month (Tera Blast on Dragonite in 2025), and would cut
    lines off whenever a thing dropped to rank N+1. So: pick the things first, then chart
    their whole history. Over a long range many things pass "ever top N", so keep the N
    with the highest peak (also keeps the chart within the 8-colour palette).
    """
    cfg = CATEGORIES[category]
    # Table and column names come from the CATEGORIES dict above, never from the user;
    # every user-chosen value goes in as a ? parameter.
    sql = f"""
        with in_range as (
            select month, {cfg['name']} as thing, {cfg['value']} as usage_share,
                   {cfg['pick_column']} as pick_value, {cfg['rank']} as thing_rank,
                   {cfg['image'] or 'null'} as image
            from presentation.{cfg['table']}
            where format = ? and cutoff = ? and smogon_pokemon = ?
              and month between ? and ?
        ),
        picked as (
            select thing, {cfg['pick']} as pick_score, any_value(image) as image
            from in_range
            group by thing
            having min(thing_rank) <= ?
            order by pick_score desc, thing
            limit ?
        ),
        -- Months where this category has data for this Pokémon. Inside those, a picked
        -- thing with no row was simply not used: 0, so its line drops instead of jumping
        -- across the gap. Outside them there is no data at all (the Pokémon wasn't in the
        -- format, or Smogon didn't publish the category yet: Tera types start 2024-08),
        -- which is "unknown", not 0, so those months get no rows.
        months as (select distinct month from in_range)
        select m.month, p.thing, coalesce(r.usage_share, 0) as usage_share, p.pick_score, p.image
        from months m
        cross join picked p
        {'left' if cfg['fill_zero'] else 'inner'} join in_range r on r.month = m.month and r.thing = p.thing
        order by m.month, p.pick_score desc
    """
    return query(sql, [fmt, cutoff, mon, start, end, top_n, top_n])


# --- Shared page pieces ---------------------------------------------------------------

def masthead(tagline: str) -> None:
    st.html(f'<div class="dm-brand">Dowsing Machine</div><div class="dm-tagline">{tagline}</div>')


def pick_format_and_cutoff(col_format, col_cutoff, only: list | None = None) -> tuple[str, int]:
    """Format and rating cutoff dropdowns. The URL wins; otherwise the last choice made
    on either page, so switching pages keeps the format. `only` limits the list (the team builder's formats)."""
    fmts = formats()
    if only is not None:
        fmts = fmts[fmts["format"].isin(only)].reset_index(drop=True)
    url, prefs = st.query_params, st.session_state.setdefault("prefs", {})
    with col_format:
        fmt = st.selectbox(
            "Format",
            fmts["format"],
            key=start_at("format", fmts["format"], url.get("format") or prefs.get("format"), "gen9ou"),
            format_func=format_label,
        )
    cutoffs = [int(c) for c in fmts.loc[fmts["format"] == fmt, "cutoffs"].iloc[0]]
    wanted = url.get("cutoff", "")
    wanted = int(wanted) if wanted.isdigit() else prefs.get("cutoff")
    with col_cutoff:
        # Default to the second-highest cutoff (1695 in OU, 1630 elsewhere): skilled players,
        # but still plenty of games. The top cutoff is a much smaller sample.
        cutoff = st.selectbox(
            "Rating cutoff",
            cutoffs,
            key=start_at("cutoff", cutoffs, wanted, cutoffs[max(len(cutoffs) - 2, 0)]),
            help=(
                "Smogon weights each team by its player's rating. 0 counts every game equally "
                f"(all players); {cutoffs[-1]} counts only the top of the ladder. Higher cutoffs "
                "show what strong players use, from fewer games."
            ),
        )
    prefs.update(format=fmt, cutoff=cutoff)
    return fmt, cutoff


X_MONTH = alt.X("month:T", title=None, axis=alt.Axis(format="%b %Y", grid=False, labelOverlap=True, labelFlush=True))


def lines_with_crosshair(df: pd.DataFrame, series: str, order: list, colors: list, value: str,
                         y_title, value_format: str = ".1%", height: int = 420, legend: bool = True,
                         strong=None) -> alt.LayerChart:
    """Lines over months, one per series, with a vertical crosshair that follows the
    pointer and a tooltip listing every series' value in that month. Clicking a legend
    entry fades the other lines. `strong` draws one series thicker (e.g. the chosen cutoff)."""
    pick = alt.selection_point(fields=[series], bind="legend")
    hover = alt.selection_point(fields=["month"], nearest=True, on="pointerover", empty=False)
    color = alt.Color(
        f"{series}:N", title=None, sort=order, scale=alt.Scale(domain=order, range=colors[: len(order)]),
        legend=alt.Legend(orient="top", labelLimit=200, symbolType="stroke", symbolStrokeWidth=3) if legend else None,
    )
    base = alt.Chart(df).encode(
        x=X_MONTH, y=alt.Y(f"{value}:Q", title=y_title, axis=alt.Axis(format="%", tickCount=5)), color=color
    )
    width = alt.value(2.5) if strong is None else alt.condition(f"datum.{series} == '{strong}'", alt.value(3.5), alt.value(1.75))
    lines = base.mark_line().encode(
        strokeWidth=width, opacity=alt.condition(pick, alt.value(1), alt.value(0.12))
    ).add_params(pick)
    points = base.mark_point(filled=True, size=64, stroke="white", strokeWidth=1.5).encode(
        opacity=alt.condition(hover, alt.value(1), alt.value(0))
    )
    # An invisible rule per month catches the pointer; the visible crosshair follows it.
    rule = (
        alt.Chart(df)
        .transform_pivot(series, value=value, groupby=["month"])
        .mark_rule(color="#8a93a3")
        .encode(
            x="month:T",
            opacity=alt.condition(hover, alt.value(0.6), alt.value(0)),
            tooltip=[alt.Tooltip("month:T", title="Month", format="%b %Y")]
            + [alt.Tooltip(f"{s}:Q", title=str(s), format=value_format) for s in order],
        )
        .add_params(hover)
    )
    return (lines + points + rule).properties(height=height)


# --- HTML pieces ----------------------------------------------------------------------
# Lists that mix sprites, names, bars and numbers are plain HTML rows rather than charts:
# they line up better, wrap on phones, and every Pokémon can be a link. Every name goes
# through esc(); the numbers are formatted here, so nothing raw reaches the page.

def esc(text) -> str:
    return html.escape(str(text), quote=True)


def bar(share: float, top: float, color: str = BLUE) -> str:
    width = 0 if not top else max(min(share / top, 1), 0) * 100
    return f'<div class="dm-track"><i style="width:{width:.1f}%;background:{color}"></i></div>'


def change_text(change, suffix: str = " pp") -> str:
    """'+4.2 pp' in blue or red with an arrow; a dash when there is nothing to compare."""
    if change is None or pd.isna(change):
        return '<span class="dm-flat">–</span>'
    if abs(change) < 0.0005:
        return f'<span class="dm-flat">0.0{suffix}</span>'
    return f'<span class="{"dm-up" if change > 0 else "dm-down"}">{"▲" if change > 0 else "▼"} {abs(change) * 100:.1f}{suffix}</span>'


def places_text(places, missing: str = "–") -> str:
    if pd.isna(places):
        return f'<span class="dm-flat">{missing}</span>'
    if places == 0:
        return '<span class="dm-flat">–</span>'
    return f'<span class="{"dm-up" if places > 0 else "dm-down"}">{"▲" if places > 0 else "▼"} {abs(int(places))}</span>'


def sparkline(values: list, width: int = 88, height: int = 24) -> str:
    """A tiny line of the last year, on its own scale (shape, not size), ending in a dot."""
    if len(values) < 2:
        return ""
    low, high = min(values), max(values)
    span = (high - low) or 1
    step = (width - 8) / (len(values) - 1)
    points = [(3 + i * step, height - 4 - (v - low) / span * (height - 8)) for i, v in enumerate(values)]
    path = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    x, y = points[-1]
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}"><polyline points="{path}" fill="none" '
        f'stroke="#8a93a3" stroke-width="1.5" stroke-linejoin="round"/><circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="{BLUE}"/></svg>'
    )
    # As an image: Streamlit strips inline <svg> from st.html.
    return f'<img src="data:image/svg+xml;base64,{base64.b64encode(svg.encode()).decode()}" alt="past year">'


def tint(types) -> str:
    """A soft background in the Pokémon's type colours."""
    colors = [TYPE_COLORS[t] for t in types if t in TYPE_COLORS] or ["#8a93a3"]
    return f"background:linear-gradient(115deg, {colors[0]}2e, {colors[-1]}14 55%, #ffffff 90%), #fff"


def mon_link(fmt: str, cutoff: int, mon: str, inner: str) -> str:
    # Relative, so it also works where the app isn't served from the site root.
    return f'<a class="dm-link" href="./?{esc(urlencode({"format": fmt, "cutoff": cutoff, "pokemon": mon}))}">{inner}</a>'


def heading(title: str, sub: str = "") -> str:
    return f'<div class="dm-h">{esc(title)}</div><div class="dm-sub">{esc(sub)}</div>'


# --- Data for the new sections --------------------------------------------------------

@st.cache_data(ttl=CACHE_TTL)
def set_snapshot(category: str, fmt: str, cutoff: int, mon: str, now, then) -> pd.DataFrame:
    """Each thing's share in two months. `then` is empty (NaN) if the category has no data
    at all in that month, and 0 if it has data but this thing wasn't used."""
    cfg = CATEGORIES[category]
    extra = {"Moves": "move_type", "Abilities": "ability_short_effect"}.get(category, "null")
    df = query(
        f"""
        select {cfg['name']} as thing, any_value({cfg['image'] or 'null'}) as image, any_value({extra}) as extra,
               coalesce(max({cfg['value']}) filter (where month = ?), 0) as now,
               max({cfg['value']}) filter (where month = ?) as before
        from presentation.{cfg['table']}
        where format = ? and cutoff = ? and smogon_pokemon = ? and month in (?, ?)
        group by thing order by now desc, thing
        """,
        [now, then, fmt, cutoff, mon, now, then],
    )
    if df["before"].notna().any():
        df["before"] = df["before"].fillna(0)
    df["change"] = df["now"] - df["before"].astype(float)
    df["label"] = df["thing"].map(pretty)
    return df


EV_NAMES = {"ev_hp": "HP", "ev_atk": "Atk", "ev_def": "Def", "ev_spa": "SpA", "ev_spd": "SpD", "ev_spe": "Spe"}


@st.cache_data(ttl=CACHE_TTL)
def spreads(fmt: str, cutoff: int, mon: str, month) -> pd.DataFrame:
    """Most common nature + EV spreads. dbt has already set leftover points to 0 and merged
    the spreads that only differed there."""
    df = query(
        """
        select nature_name, ev_hp, ev_atk, ev_def, ev_spa, ev_spd, ev_spe, usage_share as share
        from presentation.rpt_pokemon_spreads_monthly
        where format = ? and cutoff = ? and month = ? and smogon_pokemon = ?
        order by spread_rank
        """,
        [fmt, cutoff, month, mon],
    )
    df["label"] = [
        f"{pretty(r.nature_name)} · "
        + (" / ".join(f"{getattr(r, c)} {n}" for c, n in EV_NAMES.items() if getattr(r, c)) or "no investment")
        for r in df.itertuples()
    ]
    return df


@st.cache_data(ttl=CACHE_TTL)
def type_matchups(types: tuple, generation: int) -> dict:
    """Damage multiplier of every attacking type against this typing in that generation (abilities ignored)."""
    df = query(
        """
        select attacking_type, product(damage_multiplier::double) as multiplier
        from presentation.rpt_type_chart where generation_id = ? and list_contains(?, defending_type) group by attacking_type
        """,
        [generation, list(types)],
    )
    return dict(zip(df["attacking_type"], df["multiplier"]))


@st.cache_data(ttl=CACHE_TTL)
def usage_elsewhere(fmt: str, mon: str, month) -> pd.DataFrame:
    """Usage in every other format that month, at each format's second-highest cutoff."""
    return query(
        """
        with cutoffs as (
            select format, list(distinct cutoff order by cutoff desc) as c
            from presentation.rpt_format_usage_monthly where month = ? group by format
        )
        select u.format, u.cutoff, u.usage_rate, u.usage_rank
        from presentation.rpt_format_usage_monthly u join cutoffs on cutoffs.format = u.format and u.cutoff = coalesce(c[2], c[1])
        where u.month = ? and u.smogon_pokemon = ? and u.format <> ? and u.usage_rate >= 0.001
        order by u.usage_rate desc
        """,
        [month, month, mon, fmt],
    )


@st.cache_data(ttl=CACHE_TTL)
def partners(fmt: str, cutoff: int, mon: str, month) -> pd.DataFrame:
    """This month's teammates, with how much more often than chance they appear together."""
    return query(
        """
        select t.smogon_teammate as mon, t.teammate_name as name, t.teammate_sprite_url as image, t.usage_share as share,
               t.usage_share / u.usage_rate as lift
        from presentation.rpt_pokemon_teammates_monthly t
        join presentation.rpt_format_usage_monthly u
          on u.format = t.format and u.cutoff = t.cutoff and u.month = t.month and u.smogon_pokemon = t.smogon_teammate
        where t.format = ? and t.cutoff = ? and t.month = ? and t.smogon_pokemon = ?
        order by t.usage_share desc limit 6
        """,
        [fmt, cutoff, month, mon],
    )


@st.cache_data(ttl=CACHE_TTL)
def threats(fmt: str, cutoff: int, mon: str, month) -> pd.DataFrame:
    return query(
        """
        select smogon_counter as mon, counter_name as name, counter_sprite_url as image, ko_or_switch_rate as share, matchups
        from presentation.rpt_pokemon_checks_counters_monthly
        where format = ? and cutoff = ? and month = ? and smogon_pokemon = ?
        order by counter_rank limit 6
        """,
        [fmt, cutoff, month, mon],
    )


# Forms the game ties to one item, and Pokémon it ties to one Tera type: no guessing needed there.
FIXED_ITEM = re.compile(
    r"arceus.+|ogerpon(wellspring|hearthflame|cornerstone)|(giratina|dialga|palkia)origin|(zacian|zamazenta)crowned|(kyogre|groudon)primal"
)
FIXED_TERA = re.compile(r"(ogerpon|terapagos).*")


@st.cache_data(ttl=CACHE_TTL)
def readability(fmt: str, cutoff: int, month) -> pd.DataFrame:
    """How often the obvious guess is right, for every Pokémon that month.

    item, tera: share of the most common one. moves: name its four most common moves; the share of its
    real moves you got (divided by all move shares, not by 4, because Ditto only has one move).
    score: the average of the parts, without the ones the game decides.
    """
    df = query(
        """
        with items as (
            select smogon_pokemon, any_value(pokemon_usage_rate) as usage, max(usage_share) as item,
                   arg_max(item_name, usage_share) as item_guess, arg_max(item_category, usage_share) as item_category
            from presentation.rpt_pokemon_items_monthly where format = $1 and cutoff = $2 and month = $3 group by all
        ),
        teras as (
            select smogon_pokemon, max(usage_share) as tera, arg_max(tera_type, usage_share) as tera_guess
            from presentation.rpt_pokemon_tera_types_monthly where format = $1 and cutoff = $2 and month = $3 group by all
        ),
        moves as (
            select smogon_pokemon, sum(usage_share) filter (where move_rank <= 4) / sum(usage_share) as moves,
                   list(move_name order by move_rank) filter (where move_rank <= 4) as moves_guess
            from presentation.rpt_pokemon_moves_monthly where format = $1 and cutoff = $2 and month = $3 group by all
        )
        select items.*, moves.moves, moves.moves_guess, teras.tera, teras.tera_guess, u.viability_players as players
        from items join moves using (smogon_pokemon) left join teras using (smogon_pokemon)
        join presentation.rpt_format_usage_monthly u
          on u.format = $1 and u.cutoff = $2 and u.month = $3 and u.smogon_pokemon = items.smogon_pokemon
        """,
        [fmt, cutoff, month],
    )
    df["item_fixed"] = (df["item_category"] == "mega-stones") & (df["item"] > 0.99) | df["smogon_pokemon"].map(lambda m: bool(FIXED_ITEM.fullmatch(m)))
    df["tera_fixed"] = df["smogon_pokemon"].map(lambda m: bool(FIXED_TERA.fullmatch(m))) & df["tera"].notna()
    parts = pd.DataFrame({
        "item": df["item"].mask(df["item_fixed"]), "tera": df["tera"].astype(float).mask(df["tera_fixed"]), "moves": df["moves"],
    })
    df["score"] = parts.mean(axis=1)  # skips the missing ones
    df["ranked"] = (df["usage"] >= READ_MIN_USAGE) & (df["players"] >= READ_MIN_PLAYERS)
    return df


@st.cache_data(ttl=CACHE_TTL)
def format_trend(fmt: str, cutoff: int) -> pd.DataFrame:
    """Battles and diversity per month. Diversity is the effective number of Pokémon: how
    many equally popular ones would give the same spread of usage (inverse Simpson index)."""
    return query(
        """
        select month, any_value(num_battles) as battles, power(sum(usage_rate), 2) / sum(power(usage_rate, 2)) as diversity,
               sum(usage_rate) filter (where usage_rank <= 6) / 6 as top6, count(*) filter (where usage_rate >= ?) as common
        from presentation.rpt_format_usage_monthly where format = ? and cutoff = ?
        group by month order by month
        """,
        [OU_LINE, fmt, cutoff],
    )


@st.cache_data(ttl=CACHE_TTL)
def elite_picks(fmt: str, top: int, month) -> pd.DataFrame:
    """Usage among all players (cutoff 0) next to the top cutoff."""
    return with_pretty_names(query(
        """
        select smogon_pokemon, any_value(display_name) as display_name, any_value(sprite_url) as sprite_url,
               coalesce(max(usage_rate) filter (where cutoff = 0), 0) as everyone,
               coalesce(max(usage_rate) filter (where cutoff = ?), 0) as elite
        from presentation.rpt_format_usage_monthly
        where format = ? and month = ? and cutoff in (0, ?)
        group by smogon_pokemon order by elite - everyone desc
        """,
        [top, fmt, month, top],
    ))


@st.cache_data(ttl=CACHE_TTL)
def duos(fmt: str, cutoff: int, month) -> pd.DataFrame:
    """Pairs on at least 3% of teams, by how much more often than chance they appear
    together. Each pair is stored under both Pokémon, so keep one row per pair."""
    return query(
        """
        with u as (
            select smogon_pokemon, usage_rate from presentation.rpt_format_usage_monthly
            where format = ? and cutoff = ? and month = ?
        ),
        pairs as (
            select least(t.smogon_pokemon, t.smogon_teammate) as a, greatest(t.smogon_pokemon, t.smogon_teammate) as b,
                   avg(t.pokemon_usage_rate * t.usage_share) as together, avg(t.usage_share / u.usage_rate) as lift
            from presentation.rpt_pokemon_teammates_monthly t join u on u.smogon_pokemon = t.smogon_teammate
            where t.format = ? and t.cutoff = ? and t.month = ?
            group by a, b having together >= 0.03
        )
        select p.*, x.display_name as name_a, i.sprite_url as image_a, y.display_name as name_b, j.sprite_url as image_b
        from pairs p
        join presentation.rpt_pokemon x on x.smogon_pokemon = p.a
        join presentation.rpt_pokemon y on y.smogon_pokemon = p.b
        join presentation.rpt_pokemon_generations i on i.smogon_pokemon = p.a and i.generation_id = ?
        join presentation.rpt_pokemon_generations j on j.smogon_pokemon = p.b and j.generation_id = ?
        order by lift desc limit 8
        """,
        [fmt, cutoff, month, fmt, cutoff, month, generation_of(fmt), generation_of(fmt)],
    )


@st.cache_data(ttl=CACHE_TTL)
def base_speeds(mons: tuple, generation: int) -> dict:
    df = query("select smogon_pokemon, speed from presentation.rpt_pokemon_generations where generation_id = ? and list_contains(?, smogon_pokemon)", [generation, list(mons)])
    return dict(zip(df["smogon_pokemon"], df["speed"]))


@st.cache_data(ttl=CACHE_TTL)
def generation_share(fmt: str, cutoff: int) -> pd.DataFrame:
    """Per month and generation: the share of team slots its Pokémon fill, and their share of
    the pool (fully evolved Pokémon anyone used in the format that month, at any rating)."""
    return query(
        """
        select u.month, p.debut_generation as gen,
               coalesce(sum(u.usage_rate) filter (where u.cutoff = ?), 0) as slots,
               count(*) filter (where u.cutoff = 0 and g.is_fully_evolved) as pool
        from presentation.rpt_format_usage_monthly u join presentation.rpt_pokemon p using (smogon_pokemon)
        join presentation.rpt_pokemon_generations g on g.smogon_pokemon = u.smogon_pokemon and g.generation_id = ?
        where u.format = ? and u.cutoff in (0, ?) and p.debut_generation is not null
        group by u.month, p.debut_generation
        order by u.month, gen
        """,
        [cutoff, generation_of(fmt), fmt, cutoff],
    )


@st.cache_data(ttl=CACHE_TTL)
def team_formats() -> list:
    """Singles formats with current data. Not VGC: you bring 4 of 6 there, and Smogon has
    little or no matchup data for it."""
    df = query("select distinct format from presentation.rpt_team_members", [])
    return [f for f in df["format"] if "vgc" not in f]


@st.cache_data(ttl=CACHE_TTL)
def team_data(fmt: str, cutoff: int) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    members = query("select * from presentation.rpt_team_members where format = ? and cutoff = ? order by usage_rate desc, teams desc", [fmt, cutoff])
    members["display_name"] = members["display_name"].map(pretty)
    pairs = query("select smogon_pokemon, other_pokemon, teammate_lift, matchup_edge from presentation.rpt_team_pairs where format = ? and cutoff = ?", [fmt, cutoff])
    chart = query("select * from presentation.rpt_type_chart where generation_id = ?", [generation_of(fmt)]).pivot(index="attacking_type", columns="defending_type", values="damage_multiplier")
    return members.set_index("smogon_pokemon"), pairs, chart


# --- Pokémon page ---------------------------------------------------------------------

SHOW_SLUGS = {name: name.split()[0].lower() for name in CATEGORIES}  # "Tera types" -> "tera"


def cutoff_strip(fmt: str, cutoff: int, mon: str, month, all_cutoffs: pd.DataFrame) -> str:
    """The Pokémon's usage at every rating cutoff in one month: the same Pokémon can be on 6% of all
    teams and 26% of top players' teams, so one number on its own misleads. Click one to switch to it."""
    fmts = formats()
    cutoffs = [int(c) for c in fmts.loc[fmts["format"] == fmt, "cutoffs"].iloc[0]]
    rates = all_cutoffs[all_cutoffs["month"] == month].set_index("cutoff")["usage_rate"]
    names = {cutoffs[0]: "All players"} if cutoffs[0] == 0 else {}
    if len(cutoffs) > 1:
        names[cutoffs[-1]] = f"Top players ({cutoffs[-1]})"
    chips = "".join(
        f'<a class="dm-link{" on" if c == cutoff else ""}" href="./?{esc(urlencode({"format": fmt, "cutoff": c, "pokemon": mon}))}">'
        f'<span class="dm-nm">{names.get(c, c)}</span> <b class="dm-num">{f"{rates[c]:.1%}" if c in rates.index else "–"}</b></a>'
        for c in cutoffs
    )
    return f'<div class="dm-cuts"><span>By player rating:</span>{chips}</div>'


def article_link(fmt: str) -> None:
    """Point visitors to the research article about this format, if there is one."""
    if fmt in ARTICLES:
        title, teaser, address = ARTICLES[fmt]
        st.html(f'<div class="dm-article"><b>{title}</b> {teaser} <a href="{address}" target="_blank" rel="noopener">Read the article</a></div>')


def hero(info: dict, label: str, fmt: str, cutoff: int, latest, change, places, peak, strip: str = "") -> str:
    types = [t for t in (info.get("type_1"), info.get("type_2")) if isinstance(t, str)]
    stats = "".join(
        f'<div class="dm-stat"><span>{name}</span><b class="dm-num dm-r">{int(info[c])}</b>{bar(info[c], 200, TYPE_COLORS.get(types[0], BLUE))}</div>'
        for c, name in STATS.items()
    ) if info else ""
    matchups = type_matchups(tuple(types), generation_of(fmt)) if types else {}

    def chips(test) -> str:
        return "".join(
            f'<span class="dm-badge s" style="{badge_style(t)};margin:0 4px 4px 0">{t.capitalize()}{"" if m in (2, 0.5, 0) else " ×4" if m > 1 else " ×¼"}</span>'
            for t, m in sorted(matchups.items(), key=lambda i: -abs(i[1] - 1)) if test(m)
        )

    rows = [("Weak to", chips(lambda m: m > 1)), ("Resists", chips(lambda m: 0 < m < 1)), ("Immune to", chips(lambda m: m == 0))]
    defence = "".join(
        f'<div style="display:grid;grid-template-columns:78px 1fr;margin-top:3px"><span style="font-size:.8rem;color:{MUTED}">{k}</span><div>{v}</div></div>'
        for k, v in rows if v
    )
    # Regional forms count as the generation that added them; Megas came in several waves, so no number.
    debut = info.get("debut_generation")
    debut = f"Introduced in Gen {int(debut)}" if pd.notna(debut) else "Mega Evolution" if "-mega" in str(info.get("display_name")) else ""
    art = f'<img class="art" src="{esc(info["artwork_url"])}" alt="">' if info.get("artwork_url") else "<div></div>"
    return (
        f'<div class="dm-hero" style="{tint(types)}">{art}<div>'
        f'<div class="dm-eyebrow">{format_label(fmt)} · {cutoff_words(cutoff)} · {latest["month"]:%b %Y}</div>'
        f'<div class="dm-name">{esc(label)}</div>{type_badges(types)}'
        f'{f"""<span class="dm-badge" style="background:rgba(29,36,51,.08);color:{INK}">{debut}</span>""" if debut else ""}'
        f'<div class="dm-kpis"><div class="dm-kpi"><span>On teams</span><b>{latest["usage_rate"]:.1%}</b>{change_text(change)} <span>vs last month</span></div>'
        f'<div class="dm-kpi"><span>Usage rank</span><b>#{int(latest["usage_rank"])}</b>{places_text(places)} <span>vs last month</span></div>'
        f'<div class="dm-kpi"><span>Peak{f" at {cutoff}" if cutoff else ""}</span><b>{peak["usage_rate"]:.1%}</b><span>{peak["month"]:%b %Y}</span></div></div>{strip}</div>'
        f'<div>{f"""<div class="dm-eyebrow" style="margin-bottom:4px">Base stats · {int(info["base_stat_total"])} total</div>""" if info else ""}'
        f'{stats}<div style="height:8px"></div>{defence}</div></div>'
    )


def move_rows(df: pd.DataFrame) -> str:
    return "".join(
        f'<div class="dm-row dm-move"><span class="dm-nm">{esc(r.label)}</span>'
        f'<span>{f"""<span class="dm-badge s" style="{badge_style(r.extra)}">{r.extra.capitalize()}</span>""" if isinstance(r.extra, str) else ""}</span>'
        f'<div class="wide">{bar(r.now, 1, TYPE_COLORS.get(r.extra, BLUE))}</div>'
        f'<b class="dm-r dm-num">{r.now:.0%}</b><span class="dm-r dm-num">{change_text(r.change, "")}</span></div>'
        for r in df.itertuples()
    )


def pick_rows(title: str, df: pd.DataFrame, kind: str = "") -> str:
    rows = ""
    for r in df.itertuples():
        icon = ""
        if kind == "tera":
            icon = f'<span class="dm-key" style="width:16px;height:16px;margin:0 6px;background:{TYPE_COLORS.get(r.thing, "#40b5a5")}"></span>'
        elif isinstance(r.image, str):
            icon = f'<img src="{esc(r.image)}" alt="">'
        tip = f' title="{esc(r.extra)}"' if isinstance(r.extra, str) else ""
        columns = "" if icon else ' style="grid-template-columns:1fr 48px 64px"'
        rows += (
            f'<div class="dm-row dm-pick"{columns}{tip}>{icon}<span class="dm-nm">{esc(r.label)}</span>'
            f'<b class="dm-r dm-num">{r.now:.0%}</b><span class="dm-r dm-num">{change_text(r.change, "")}</span></div>'
        )
    return f'<div class="dm-eyebrow" style="margin-bottom:2px">{title}</div><div style="margin-bottom:16px">{rows}</div>'


def set_section(mon_label: str, fmt: str, cutoff: int, mon: str, now, then) -> None:
    """The set right now, then what changed most since `then`."""
    snaps = {c: set_snapshot(c, fmt, cutoff, mon, now, then) for c in ("Moves", "Items", "Abilities", "Tera types")}
    compare = f" Arrows: change since {then:%b %Y}, in percentage points." if then != now else ""

    def used(category: str, n: int) -> pd.DataFrame:
        df = snaps[category]
        return df[df["now"] >= 0.005].head(n)

    with st.container(border=True, key="card_set"):
        st.html(heading(f"The {mon_label} set, {now:%B %Y}", f"Share of {mon_label}'s teams running each option.{compare}"))
        left, right = st.columns([1.25, 1], gap="large")
        with left:
            st.html('<div class="dm-eyebrow">Moves (four per set)</div>' + move_rows(used("Moves", 10)))
            ev = spreads(fmt, cutoff, mon, now).head(4)
            if not ev.empty:
                points = "Stat Points" if fmt.startswith("gen9champions") else "EVs"
                st.html(
                    f'<div class="dm-eyebrow" style="margin-top:10px">Nature and {points}</div>'
                    + "".join(
                        f'<div class="dm-row" style="grid-template-columns:1fr 48px 72px"><span class="dm-nm" style="white-space:normal">{esc(r.label)}</span>'
                        f'<b class="dm-r dm-num">{r.share:.0%}</b><span></span></div>' for r in ev.itertuples()
                    )
                )
        with right:
            body = pick_rows("Item", used("Items", 5)) + pick_rows("Ability", used("Abilities", 3))
            if not used("Tera types", 1).empty:
                body += pick_rows("Tera type", used("Tera types", 4), "tera")
            st.html(body)

    if then == now:
        return
    changes = pd.concat([df.assign(kind=CATEGORIES[c]["singular"]) for c, df in snaps.items()], ignore_index=True)
    changes = changes[changes["change"].abs() >= 0.05]
    changes = changes.loc[changes["change"].abs().sort_values(ascending=False).index].head(5)
    with st.container(border=True, key="card_changes"):
        st.html(heading("What changed", f"The biggest shifts in the set between {then:%B %Y} and {now:%B %Y}."))
        if changes.empty:
            st.caption("Nothing moved by 5 points or more: the set is stable.")
        else:
            st.html('<div class="dm-grid">' + "".join(
                f'<div class="dm-tile"><span class="dm-eyebrow">{r.kind}</span><b>{esc(r.label)}</b>'
                f'<span class="dm-num">{r.before:.0%} → {r.now:.0%}</span> &nbsp;{change_text(r.change, "")}</div>'
                for r in changes.itertuples()
            ) + "</div>")


def read_section(mon_label: str, fmt: str, cutoff: int, mon: str, now) -> None:
    """How often you'd guess each part of the set, next to the format's other common Pokémon."""
    df = readability(fmt, cutoff, now)
    mine = df[df["smogon_pokemon"] == mon]
    if mine.empty:
        return
    r = mine.iloc[0]
    others = df[df["ranked"] & (df["smogon_pokemon"] != mon)]
    verdict = ""
    if r["players"] < READ_MIN_PLAYERS:
        verdict = f"Only {int(r['players'])} player{'s' if r['players'] != 1 else ''} used it, so this mostly shows their habits."
    elif len(others) >= 10:
        easier = (others["score"] < r["score"]).mean()
        share = "all" if easier in (0, 1) else f"{max(easier, 1 - easier):.0%} of"
        verdict = f"{'Easier' if easier >= 0.5 else 'Harder'} to read than {share} the other Pokémon on at least {READ_MIN_USAGE:.0%} of teams."
    rows = [("Item", pretty(r["item_guess"]), "item", r["item_fixed"])]
    if pd.notna(r["tera"]):
        rows.append(("Tera type", pretty(r["tera_guess"]), "tera", r["tera_fixed"]))
    rows.append(("Moves", ", ".join(pretty(m) for m in r["moves_guess"]), "moves", False))
    body = ""
    for label, guess, part, fixed in rows:
        typical = others.loc[~others[f"{part}_fixed"], part].median() if part != "moves" else others["moves"].median()
        right = "fixed by the game" if fixed else f"typical {typical:.0%}" if len(others) >= 10 and pd.notna(typical) else ""
        body += (
            f'<div class="dm-row dm-read"><span class="dm-flat">{label}</span><span class="dm-nm" style="white-space:normal">{esc(guess)}</span>'
            f'<div class="wide">{bar(r[part], 1, "#8a93a3" if fixed else BLUE)}</div><b class="dm-r dm-num">{r[part]:.0%}</b><span class="dm-r dm-num dm-flat wide" style="font-size:.78rem;white-space:normal">{right}</span></div>'
        )
    with st.container(border=True, key="card_read"):
        st.html(heading(f"How easy is {mon_label} to read?", (
            f"Always guess the most common option, and this is how often you'd be right in {now:%B %Y}. For moves: name these four, and this is the share of its real moves you'd get. {verdict}"
        )) + body)


def partner_section(mon_label: str, fmt: str, cutoff: int, mon: str, now) -> None:
    left, right = st.columns(2, gap="medium")
    with left, st.container(border=True, key="card_partners", height="stretch"):
        st.html(heading("Best partners", f"Share of {mon_label}'s teams with each partner. ×2 means twice as often as its usage alone predicts."))
        df = partners(fmt, cutoff, mon, now)
        st.html("".join(
            f'<div class="dm-row dm-partner"><img src="{esc(r.image)}" alt="">{mon_link(fmt, cutoff, r.mon, f"""<span class="dm-nm">{esc(pretty(r.name))}</span>""")}'
            f'<div class="wide">{bar(r.share, 1)}</div><b class="dm-r dm-num">{r.share:.0%}</b><span class="dm-r dm-num dm-flat">×{r.lift:.1f}</span></div>'
            for r in df.itertuples()
        ) or f'<div class="dm-sub">No teammate data for {now:%b %Y}.</div>')
    with right, st.container(border=True, key="card_threats", height="stretch"):
        st.html(heading("Biggest threats", f"How often each one KOs {mon_label} or forces it out when they meet. In Smogon's order, which favours large samples."))
        df = threats(fmt, cutoff, mon, now)
        st.html("".join(
            f'<div class="dm-row dm-partner"><img src="{esc(r.image)}" alt="">{mon_link(fmt, cutoff, r.mon, f"""<span class="dm-nm">{esc(pretty(r.name))}</span>""")}'
            f'<div class="wide">{bar(r.share, 1, RED)}</div><b class="dm-r dm-num">{r.share:.0%}</b><span class="dm-r dm-num dm-flat">{r.matchups:,.0f} matchups</span></div>'
            for r in df.itertuples()
        ) or f'<div class="dm-sub">Smogon has no checks and counters for this Pokémon in {now:%b %Y}.</div>')


def pokemon_page() -> None:
    st.html(CSS)
    url = st.query_params
    title, c1, c2, c3 = st.columns([2.1, 1.5, 1.1, 1.7], vertical_alignment="bottom")
    with title:
        masthead("How Pokémon sets change, month by month")
    fmt, cutoff = pick_format_and_cutoff(c1, c2)
    mons = pokemon_options(fmt, cutoff)
    with c3:
        mon = st.selectbox(
            "Pokémon",
            mons["smogon_pokemon"],
            key=start_at("pokemon", mons["smogon_pokemon"], url.get("pokemon"), "dragonite"),
            format_func=dict(zip(mons["smogon_pokemon"], mons["label"])).get,
            help="Sorted by peak usage in this format. Type to search.",
        )
    mon_label = mons.loc[mons["smogon_pokemon"] == mon, "label"].iloc[0]

    # --- Who it is, what it runs now, and what changed ---
    all_cutoffs = usage_by_cutoff(fmt, mon)
    usage = all_cutoffs[all_cutoffs["cutoff"] == cutoff]
    latest = usage.iloc[-1]
    now = latest["month"]
    before = usage[usage["month"] == now - pd.DateOffset(months=1)]
    st.html(hero(
        pokemon_info(mon, generation_of(fmt)), mon_label, fmt, cutoff, latest,
        latest["usage_rate"] - before["usage_rate"].iloc[0] if not before.empty else None,
        before["usage_rank"].iloc[0] - latest["usage_rank"] if not before.empty else float("nan"),
        usage.loc[usage["usage_rate"].idxmax()],
        cutoff_strip(fmt, cutoff, mon, now, all_cutoffs),
    ))
    article_link(fmt)
    last_month = months_for(fmt, cutoff)[-1]
    if now < last_month:
        st.info(f"{mon_label} was last seen here in {now:%B %Y}, so that is the month shown (the latest data is {last_month:%B %Y}).")
    if latest["usage_rate"] < LOW_USAGE:
        st.warning(
            f"{mon_label} is on under {LOW_USAGE:.0%} of {format_label(fmt)} teams, so the shares below come from few "
            "teams and jump around. Try a lower cutoff or another format."
        )
    # A year earlier, or the first month it has if its history is shorter.
    older = usage[usage["month"] <= now - pd.DateOffset(months=12)]
    then = older["month"].iloc[-1] if not older.empty else usage["month"].iloc[0]
    set_section(mon_label, fmt, cutoff, mon, now, then)
    read_section(mon_label, fmt, cutoff, mon, now)
    partner_section(mon_label, fmt, cutoff, mon, now)

    # --- History: the filters that only matter here sit here ---
    with st.container(border=True, key="card_history"):
        st.html(heading(f"How the {mon_label} set got here", "Pick a part of the set and follow it month by month."))
        # Terastallization only exists in Gen 9. (Champions keeps the tab, with a note saying why it's empty.)
        shown = [c for c in CATEGORIES if c != "Tera types" or generation_of(fmt) == 9]
        category = st.segmented_control(
            "Show", shown, key=start_at("show", shown, *[c for c in shown if SHOW_SLUGS[c] == url.get("show")]),
            required=True, label_visibility="collapsed",
        )
        months = months_for(fmt, cutoff)
        c5, c6 = st.columns([3.4, 1], gap="large")
        with c5:
            if len(months) > 1:
                start, end = st.select_slider(
                    "Months", options=months, value=(months[0], months[-1]), format_func=lambda m: m.strftime("%b %Y")
                )
            else:
                start = end = months[0]
        with c6:
            wanted_top = int(url["top"]) if url.get("top", "").isdigit() else None
            top_n = st.slider(
                "Top N", 1, len(PALETTE), key=start_at("top", range(1, len(PALETTE) + 1), wanted_top, len(PALETTE)),
                help=(
                    "Shows the N with the highest peak share in the range, so something big for only a few months "
                    "still shows up. Checks and counters: the N with the best average score over the range."
                ),
            )
        st.query_params.update(format=fmt, cutoff=str(cutoff), pokemon=mon, show=SHOW_SLUGS[category], top=str(top_n))
        history_section(mon_label, category, fmt, cutoff, mon, start, end, top_n, usage["month"].iloc[0])

    left, right = st.columns([2.2, 1], gap="medium")
    with left, st.container(border=True, key="card_usage", height="stretch"):
        usage_section(mon_label, all_cutoffs, cutoff, start, end)
    with right, st.container(border=True, key="card_elsewhere", height="stretch"):
        st.html(heading("In other formats", f"Usage in {now:%B %Y}, at each format's second-highest cutoff."))
        other = usage_elsewhere(fmt, mon, now)
        st.html("".join(
            f'<div class="dm-row" style="grid-template-columns:minmax(0,1fr) 48px 44px">'
            f'<a class="dm-link" href="./?{esc(urlencode({"format": r.format, "cutoff": r.cutoff, "pokemon": mon}))}"><span class="dm-nm" style="white-space:normal">{format_label(r.format)}</span></a>'
            f'<b class="dm-r dm-num">{r.usage_rate:.1%}</b><span class="dm-r dm-num dm-flat">#{int(r.usage_rank)}</span></div>'
            for r in other.itertuples()
        ) or '<div class="dm-sub">Not used anywhere else that month (at least 0.1% of teams).</div>')


def small_multiples(hist: pd.DataFrame, order: list, category: str) -> alt.FacetChart:
    """One small chart per thing: its own line in colour, every other line in faint grey
    behind it for context. Nobody has to match colours to a legend, and lines that sit on
    top of each other (Earthquake vs Dragon Dance) stay readable. All panels share one
    y-axis, so heights compare across panels."""
    # Each panel needs every line (the grey ones too), so copy the data once per panel
    # and flag which line is the panel's own. Tiny: at most 8 x 8 x 49 rows.
    panels = pd.concat([hist.assign(panel=p) for p in order], ignore_index=True)
    panels["own"] = panels["label"] == panels["panel"]
    # One row per panel carries its sprite/icon (drawn once, not once per month).
    panels["icon"] = panels["own"] & ~panels.duplicated(["panel", "own"])
    columns = min(len(order), 4)
    width = int(1124 / columns) - 46
    color = alt.Color("label:N", title=None, scale=alt.Scale(domain=order, range=PALETTE[: len(order)]), legend=None)

    hover = alt.selection_point(fields=["month"], nearest=True, on="pointerover", empty=False)
    base = alt.Chart().encode(
        x=X_MONTH, y=alt.Y("usage_share:Q", title=None, axis=alt.Axis(format="%", tickCount=4, minExtent=38))
    )
    context = base.transform_filter("!datum.own").mark_line(strokeWidth=1, color=FAINT).encode(detail="label:N")
    own_area = base.transform_filter("datum.own").mark_area(opacity=0.10).encode(color=color)
    own = base.transform_filter("datum.own").mark_line(strokeWidth=2.25).encode(color=color)
    # Hovering any panel marks the same month in all of them, with the value in a tooltip.
    dots = (
        base.transform_filter("datum.own")
        .mark_point(filled=True, size=60, stroke="white", strokeWidth=1.5)
        .encode(
            color=color,
            opacity=alt.condition(hover, alt.value(1), alt.value(0)),
            tooltip=[
                alt.Tooltip("label:N", title=CATEGORIES[category]["singular"]),
                alt.Tooltip("month:T", title="Month", format="%b %Y"),
                alt.Tooltip("usage_share:Q", title=CATEGORIES[category]["measure"], format=".1%"),
            ],
        )
        .add_params(hover)
    )
    layers = [context, own_area, own, dots]
    if hist["image"].notna().any():
        # Sprite at the right end of the panel's title row (above the plot, clear of the lines).
        layers.append(
            base.transform_filter("datum.icon").mark_image(width=40, height=40)
            .encode(url="image:N", x=alt.value(width - 20), y=alt.value(-22))
        )
    return (
        alt.layer(*layers, data=panels)
        .properties(width=width, height=150)
        .facet(
            facet=alt.Facet(
                "panel:N", sort=order, title=None,
                header=alt.Header(labelFontSize=14, labelFontWeight="bold", labelAnchor="start", labelPadding=4, labelColor=INK),
            ),
            columns=columns,
            spacing={"row": 34, "column": 34},
        )
    )


def first_vs_last(hist: pd.DataFrame, order: list) -> tuple[alt.LayerChart, pd.Timestamp, pd.Timestamp]:
    """Each thing's value in the last month of the range as a bar, with a dark tick at
    its value in the first month: what changed, at a glance."""
    first, last = hist["month"].min(), hist["month"].max()
    wide = hist[hist["month"].isin([first, last])].pivot_table(index=["label"], columns="month", values="usage_share")
    df = pd.DataFrame({
        "label": wide.index,
        "last": wide.get(last, pd.Series(dtype=float)).reindex(wide.index).values,
        "first": wide.get(first, pd.Series(dtype=float)).reindex(wide.index).values,
    })
    df["change"] = df["last"] - df["first"]
    df["text"] = [
        f"{l:.0%}" + (f"   {pp(c)}" if pd.notna(c) and first != last else "") if pd.notna(l) else "–"
        for l, c in zip(df["last"], df["change"])
    ]
    df["text_at"] = df[["last", "first"]].max(axis=1)
    sort = df.sort_values("last", ascending=False)["label"].tolist()
    y = alt.Y("label:N", sort=sort, title=None, axis=alt.Axis(ticks=False, domain=False, labelFontSize=13, labelLimit=180))
    x_scale = alt.Scale(domain=[0, float(df[["last", "first"]].max().max()) * 1.25 or 1])
    color = alt.Color("label:N", scale=alt.Scale(domain=order, range=PALETTE[: len(order)]), legend=None)
    tooltip = [
        alt.Tooltip("label:N", title="Name"),
        alt.Tooltip("first:Q", title=f"{first:%b %Y}", format=".1%"),
        alt.Tooltip("last:Q", title=f"{last:%b %Y}", format=".1%"),
    ]
    base = alt.Chart(df).encode(y=y)
    bars = base.mark_bar(cornerRadiusEnd=4, height=20).encode(
        x=alt.X("last:Q", title=None, scale=x_scale, axis=alt.Axis(format="%", tickCount=5, grid=True)), color=color, tooltip=tooltip
    )
    layers = [bars]
    if first != last:
        layers.append(base.mark_tick(color=INK, thickness=2.5, size=28).encode(x="first:Q", tooltip=tooltip))
    layers.append(base.mark_text(align="left", dx=8, fontSize=12, color=MUTED).encode(x="text_at:Q", text="text:N"))
    return alt.layer(*layers).properties(height=36 * len(sort)), first, last


def cutoff_label(c: int, cutoffs: list) -> str:
    if c == 0:
        return "0 (all games)"
    return f"{c}+ (top of ladder)" if c == cutoffs[-1] else f"{c}+"


def history_section(mon_label: str, category: str, fmt: str, cutoff: int, mon: str, start, end, top_n: int, mon_first) -> None:
    url = st.query_params
    hist = category_history(category, fmt, cutoff, mon, start, end, top_n)
    if hist.empty:
        if category == "Tera types" and fmt.startswith("gen9champions"):
            st.info("Pokémon Champions has no Terastallization, so there are no Tera types to show.")
        else:
            st.info(f"No {category.lower()} data for {mon_label} in this range.")
    else:
        hist["label"] = hist["thing"].map(pretty)
        # Colour follows the thing, never its rank: slots go out by peak share in the range (peak
        # score for counters), so a thing keeps its colour from month to month.
        order = hist.groupby("label")["pick_score"].max().sort_values(ascending=False).index.tolist()
        st.caption(CATEGORY_NOTES[category])
        first_month = hist["month"].min()
        if first_month > max(start, mon_first):
            st.caption(f"No {category.lower()} data for {mon_label} before {first_month:%b %Y}.")

        over_time, snapshot, table_tab = st.tabs(["Over time", "First vs last month", "Table"])
        with over_time:
            view = st.segmented_control(
                "View", ["Separate", "Combined"],
                key=start_at("view", ["Separate", "Combined"], "Combined" if url.get("view") == "combined" else "Separate"),
                required=True, label_visibility="collapsed",
            )
            if view == "Combined":
                st.query_params["view"] = "combined"
                st.caption("Click a legend entry to highlight it; shift-click to add more, double-click to reset.")
                st.altair_chart(
                    lines_with_crosshair(hist, "label", order, PALETTE, "usage_share", CATEGORIES[category]["measure"]),
                    width="stretch",
                )
            else:
                if "view" in st.query_params:
                    del st.query_params["view"]
                st.altair_chart(small_multiples(hist, order, category))
        with snapshot:
            chart, first, last = first_vs_last(hist, order)
            if first == last:
                st.caption(f"Only one month in the range ({last:%b %Y}). Widen the range to compare.")
            else:
                st.caption(
                    f"Bars: {last:%b %Y}. Dark tick: {first:%b %Y}. The number after each bar is the change in "
                    "percentage points (pp)."
                )
            st.altair_chart(chart, width="stretch")
        with table_tab:
            # Exact values, and readable without colour. One row per thing (same order as
            # the charts), months newest first. In percent (x100) so every cell gets the
            # same one-decimal format.
            table = hist.pivot(index="label", columns="month", values="usage_share").loc[order] * 100
            table = table[sorted(table.columns, reverse=True)]
            table.columns = [m.strftime("%Y-%m") for m in table.columns]
            images = hist.groupby("label")["image"].first()
            if images.notna().any():
                table.insert(0, "image", images.loc[order])
            st.dataframe(
                table.rename_axis(CATEGORIES[category]["singular"]),
                width="stretch",
                column_config={
                    "image": st.column_config.ImageColumn("", width="small"),
                    **{c: st.column_config.NumberColumn(c, format="%.1f%%") for c in table.columns if c != "image"},
                },
            )


def usage_section(mon_label: str, all_cutoffs: pd.DataFrame, cutoff: int, start, end) -> None:
    usage = all_cutoffs[(all_cutoffs["cutoff"] == cutoff) & all_cutoffs["month"].between(start, end)]
    st.html(heading(f"{mon_label} usage over time", "Share of all teams with this Pokémon. Big jumps usually mean a tier or ban change, not a trend."))
    by_cutoff = st.segmented_control(
        "Usage view", ["This cutoff", "All cutoffs"], default="This cutoff", required=True, label_visibility="collapsed",
        help="All cutoffs: do strong players use it more or less than everyone else?",
    )
    x_month = X_MONTH
    if usage["month"].nunique() <= 6:
        x_month = alt.X("month:T", title=None, axis=alt.Axis(format="%b %Y", grid=False, labelFlush=True, values=[alt.DateTime(year=m.year, month=m.month, date=1) for m in usage["month"]]))
    if by_cutoff == "This cutoff":
        chart = (
            alt.Chart(usage)
            .encode(
                x=x_month,
                y=alt.Y("usage_rate:Q", title="Usage", axis=alt.Axis(format="%", tickCount=5)),
                tooltip=[
                    alt.Tooltip("month:T", title="Month", format="%b %Y"),
                    alt.Tooltip("usage_rate:Q", title="Usage", format=".1%"),
                    alt.Tooltip("usage_rank:Q", title="Rank"),
                ],
            )
        )
        st.altair_chart(
            (chart.mark_area(color=BLUE, opacity=0.12) + chart.mark_line(color=BLUE, strokeWidth=2.5)
             + chart.mark_point(color=BLUE, filled=True, size=36)).properties(height=240),
            width="stretch",
        )
    else:
        cutoffs = sorted(all_cutoffs["cutoff"].unique().tolist())
        df = all_cutoffs[(all_cutoffs["month"] >= start) & (all_cutoffs["month"] <= end)].copy()
        df["cutoff_label"] = [cutoff_label(c, cutoffs) for c in df["cutoff"]]
        labels = [cutoff_label(c, cutoffs) for c in cutoffs]
        st.altair_chart(
            lines_with_crosshair(df, "cutoff_label", labels, ORDINAL[-len(labels):], "usage_rate", "Usage",
                                 height=300, strong=cutoff_label(cutoff, cutoffs)),
            width="stretch",
        )
        st.caption("Darker = higher rating cutoff. The cutoff picked above is drawn thicker.")



# --- Format overview page -------------------------------------------------------------

def podium(now: pd.DataFrame, fmt: str, cutoff: int) -> str:
    cards = ""
    for r in now.head(3).itertuples():
        types = [t for t in (r.type_1, r.type_2) if isinstance(t, str)]
        cards += mon_link(fmt, cutoff, r.smogon_pokemon, (
            f'<div class="dm-pod" style="{tint(types)}"><img src="{esc(pokemon_info(r.smogon_pokemon, generation_of(fmt)).get("artwork_url") or r.sprite_url)}" alt="">'
            f'<div><div class="dm-eyebrow">#{r.usage_rank} most used</div><div class="dm-h dm-nm">{esc(r.display_name)}</div>'
            f'<div class="big">{r.usage_rate:.1%}</div>{change_text(r.usage_rate_change)}</div></div>'
        ))
    return f'<div class="dm-podium">{cards}</div>'


def ranking_rows(now: pd.DataFrame, trend: dict, fmt: str, cutoff: int, has_prev: bool) -> str:
    top = now["usage_rate"].max()
    return "".join(
        f'<div class="dm-row dm-rank"><span class="dm-flat dm-num dm-r">{r.usage_rank}</span><img src="{esc(r.sprite_url)}" alt="">'
        f'{mon_link(fmt, cutoff, r.smogon_pokemon, f"""<span class="dm-nm">{esc(r.display_name)}</span>""")}'
        f'<div class="wide">{bar(r.usage_rate, top)}</div><b class="dm-r dm-num">{r.usage_rate:.1%}</b>'
        f'<span class="wide">{sparkline(trend.get(r.smogon_pokemon, []))}</span>'
        f'<span class="dm-r dm-num">{places_text(r.prev_month_usage_rank - r.usage_rank, "new" if has_prev else "–")}</span></div>'
        for r in now.head(20).itertuples()
    )


def mover_rows(df: pd.DataFrame, fmt: str, cutoff: int) -> str:
    return "".join(
        f'<div class="dm-row dm-mover"><img src="{esc(r.sprite_url)}" alt="">{mon_link(fmt, cutoff, r.smogon_pokemon, f"""<span class="dm-nm">{esc(r.display_name)}</span>""")}'
        f'<span class="dm-r dm-num dm-flat">{r.usage_rate_prev:.1%} → {r.usage_rate:.1%}</span><span class="dm-r dm-num">{change_text(r.change, "")}</span></div>'
        for r in df.itertuples()
    )


def power_creep_section(fmt: str, cutoff: int, month) -> None:
    """Do newer Pokémon take more than their fair share of team slots?"""
    df = generation_share(fmt, cutoff)
    df["share"] = df["slots"] / df.groupby("month")["slots"].transform("sum")
    df["fair"] = df["pool"] / df.groupby("month")["pool"].transform("sum")
    now = df[df["month"] == month]
    if now.empty or now["slots"].sum() == 0:
        return
    newest = int(df["gen"].max())
    with st.container(border=True, key="card_creep"):
        st.html(heading("Power creep", "Share of team slots by the generation each Pokémon debuted in, against that generation's share of the Pokémon people use here. "
                        "×2 means twice its fair share. Regional forms count as the generation that added them."))
        left, right = st.columns([1, 1.1], gap="large")
        with left:
            top = now["share"].max()
            head = '<div class="dm-row dm-gen dm-flat" style="font-size:.76rem"><span></span><span></span><span class="dm-r">Slots</span><span class="dm-r">Pokémon</span><span class="dm-r">Index</span></div>'
            st.html(head + "".join(
                f'<div class="dm-row dm-gen"><b>Gen {int(r.gen)}</b>{bar(r.share, top, BLUE if r.gen == newest else "#8a93a3")}<b class="dm-r dm-num">{r.share:.0%}</b>'
                f'<span class="dm-r dm-num dm-flat">{r.fair:.0%}</span><b class="dm-r dm-num">{f"×{r.share / r.fair:.1f}" if r.fair else "–"}</b></div>'
                for r in now.itertuples()
            ))
        with right:
            line = df[(df["gen"] == newest) & (df["month"] <= month)]
            st.html(f'<div class="dm-eyebrow">Gen {newest} over time: slots (blue) against fair share (grey)</div>')
            base = alt.Chart(line).encode(x=X_MONTH, tooltip=[
                alt.Tooltip("month:T", title="Month", format="%b %Y"), alt.Tooltip("share:Q", title="Team slots", format=".0%"), alt.Tooltip("fair:Q", title="Fair share", format=".0%")])
            y = alt.Y("share:Q", title=None, axis=alt.Axis(format="%", tickCount=4), scale=alt.Scale(domainMin=0))
            st.altair_chart((
                base.mark_line(color="#8a93a3", strokeDash=[4, 4]).encode(y=alt.Y("fair:Q", title=None))
                + base.mark_line(color=BLUE, strokeWidth=2.5).encode(y=y) + base.mark_point(color=BLUE, filled=True, size=30).encode(y=y)
            ).properties(height=270), width="stretch")


def read_rows(df: pd.DataFrame, fmt: str, cutoff: int, has_tera: bool) -> str:
    def part(value, fixed: bool) -> str:
        return f'<span class="dm-r dm-num dm-flat wide"{" style='font-size:.76rem'" if fixed else ""}>{"fixed" if fixed else "–" if pd.isna(value) else f"{value:.0%}"}</span>'

    head = f'<div class="dm-row dm-easy dm-flat" style="font-size:.76rem"><span></span><span></span><span class="dm-r wide">Item</span><span class="dm-r wide">{"Tera" if has_tera else ""}</span><span class="dm-r wide">Moves</span><span class="dm-r">Average</span></div>'
    return head + "".join(
        f'<div class="dm-row dm-easy"><img src="{esc(r.sprite_url)}" alt="">{mon_link(fmt, cutoff, r.smogon_pokemon, f"""<span class="dm-nm">{esc(r.display_name)}</span>""")}'
        f'{part(r.item, r.item_fixed)}{part(r.tera, r.tera_fixed) if has_tera else "<span class='wide'></span>"}{part(r.moves, False)}<b class="dm-r dm-num">{r.score:.0%}</b></div>'
        for r in df.itertuples()
    )


def read_lists(now: pd.DataFrame, fmt: str, cutoff: int, month) -> None:
    """The format's most and least predictable sets."""
    df = readability(fmt, cutoff, month).merge(now[["smogon_pokemon", "display_name", "sprite_url"]], on="smogon_pokemon")
    df = df[df["ranked"]].sort_values(["score", "smogon_pokemon"], ascending=[False, True])
    if len(df) < 12:  # two lists of six would overlap, or say little
        return
    has_tera = df["tera"].notna().any()
    with st.container(border=True, key="card_easy"):
        st.html(heading("Easy and hard to read", (
            f"How often the most common guess is right, for the {len(df)} Pokémon on at least {READ_MIN_USAGE:.0%} of teams and used by {READ_MIN_PLAYERS} or more players. "
            "“Fixed” parts are decided by the game, like a Mega Stone, and don't count in the average."
        )))
        left, right = st.columns(2, gap="large")
        with left:
            st.html('<div class="dm-eyebrow">Easiest to read</div>' + read_rows(df.head(6), fmt, cutoff, has_tera))
        with right:
            st.html('<div class="dm-eyebrow">Hardest to read</div>' + read_rows(df.tail(6)[::-1], fmt, cutoff, has_tera))


def overview_page() -> None:
    st.html(CSS)
    url = st.query_params
    title, c1, c2, c3 = st.columns([2.1, 1.5, 1.1, 1.3], vertical_alignment="bottom")
    with title:
        masthead("A format at a glance: who's on top, who's moving")
    fmt, cutoff = pick_format_and_cutoff(c1, c2)
    months = months_for(fmt, cutoff)
    wanted = pd.Timestamp(url["month"]) if re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", url.get("month", "")) else None
    with c3:
        month = st.selectbox(
            "Month", months[::-1], key=start_at("month", months[::-1], wanted), format_func=lambda m: m.strftime("%B %Y")
        )
    st.query_params.from_dict({"format": fmt, "cutoff": str(cutoff), "month": f"{month:%Y-%m}"})

    now = format_month(fmt, cutoff, month)
    prev_month = month - pd.DateOffset(months=1)
    has_prev = prev_month in set(months)
    prev = format_month(fmt, cutoff, prev_month) if has_prev else now.iloc[0:0]
    year = [m for m in months if month - pd.DateOffset(months=12) <= m <= month]

    # Change in usage from last month, including Pokémon that weren't used in one of the two
    # months (0 there), among those on at least 1% of teams in either month.
    columns = ["smogon_pokemon", "display_name", "sprite_url", "usage_rate"]
    moves = now[columns].merge(prev[columns], on="smogon_pokemon", how="outer", suffixes=("", "_prev"))
    for col in ("display_name", "sprite_url"):
        moves[col] = moves[col].fillna(moves[f"{col}_prev"])
    moves[["usage_rate", "usage_rate_prev"]] = moves[["usage_rate", "usage_rate_prev"]].fillna(0)
    moves["change"] = moves["usage_rate"] - moves["usage_rate_prev"]
    moves = moves[moves[["usage_rate", "usage_rate_prev"]].max(axis=1) >= LOW_USAGE]

    battles = int(now["num_battles"].iloc[0])
    if battles < FEW_BATTLES:
        st.warning(f"Only {battles:,} battles were played in {format_label(fmt)} this month, so a few players can move every number below.")
    st.html(podium(now, fmt, cutoff))
    article_link(fmt)

    # --- Headline numbers ---
    trend = format_trend(fmt, cutoff)
    trend = trend[trend["month"].isin(year)]
    last = trend.iloc[-1]
    one_back = trend[trend["month"] == prev_month]
    k1, k2, k3, k4 = st.columns(4)

    def tile(column, key: str, label: str, col: str, show, show_change, help_text: str) -> None:
        """One number with its change since last month and its past year as a line."""
        delta = show_change(last[col], one_back[col].iloc[0]) if not one_back.empty else None
        with column, st.container(key=f"card_{key}"):
            st.metric(label, show(last[col]), delta=delta, delta_color="off", border=True,
                      delta_arrow="off" if delta and not delta.strip("+-0.% p") else "auto",
                      chart_data=trend[col].tolist(), chart_type="line", help=f"{help_text} Line: the past year.")

    tile(k1, "k1", "Battles", "battles", lambda v: f"{int(v):,}", lambda v, p: f"{v / p - 1:+.0%}",
         "Games played this month, at all ratings.")
    tile(k2, "k2", "Meta diversity", "diversity", lambda v: f"{v:.0f}", lambda v, p: f"{v - p:+.1f}",
         "The effective number of Pokémon: how many equally popular ones would give the same spread of usage. "
         "Higher means more variety; lower means a few dominate.")
    tile(k3, "k3", "Slots held by the top 6", "top6", lambda v: f"{v:.0%}", lambda v, p: pp(v - p),
         "Share of all team slots filled by the six most used Pokémon.")
    tile(k4, "k4", "Pokémon in common use", "common", lambda v: f"{int(v)}", lambda v, p: f"{int(v - p):+d}",
         f"Pokémon on at least {OU_LINE:.2%} of teams, the usage line Smogon uses for its tiers.")

    # --- Ranking and movers ---
    left, right = st.columns([1.45, 1], gap="medium")
    with left, st.container(border=True, key="card_ranking", height="stretch"):
        st.html(heading(f"Top 20, {month:%B %Y}", "Share of teams with each Pokémon, its past year (each line on its own scale), and places gained or lost since last month. Click a name to open it."))
        hist = format_history(fmt, cutoff, year[0], month, tuple(now.head(20)["smogon_pokemon"]))
        # A month with no row means it wasn't used: 0, not a gap.
        wide = hist.pivot(index="month", columns="smogon_pokemon", values="usage_rate").reindex(year).fillna(0)
        st.html(ranking_rows(now, {m: wide[m].tolist() for m in wide}, fmt, cutoff, has_prev))
    with right, st.container(border=True, key="card_movers", height="stretch"):
        if not has_prev:
            st.html(heading("Rising and falling", "No data for the month before, so nothing to compare with."))
        else:
            st.html(
                heading("Rising", f"Biggest gains since {prev_month:%B %Y}, in percentage points.")
                + mover_rows(moves[moves["change"] > 0].nlargest(8, "change"), fmt, cutoff)
                + '<div style="height:22px"></div>' + heading("Falling", "Big jumps usually mean a tier or ban change, not a trend.")
                + mover_rows(moves[moves["change"] < 0].nsmallest(8, "change"), fmt, cutoff)
            )

    # --- Who picks what, and what goes with what ---
    left, right = st.columns(2, gap="medium")
    cutoffs = [int(c) for c in formats().set_index("format").loc[fmt, "cutoffs"]]
    with left, st.container(border=True, key="card_elite", height="stretch"):
        st.html(heading("What strong players pick differently", f"Usage among all players against the {cutoffs[-1]} rating cutoff, the top of the ladder. The largest gaps each way."))
        elite = elite_picks(fmt, cutoffs[-1], month)
        elite = pd.concat([elite[elite["elite"] > elite["everyone"]].head(6), elite[elite["elite"] < elite["everyone"]].tail(4)])
        scale = max(float(elite[["elite", "everyone"]].max().max()), 0.01) if not elite.empty else 1
        low, high = ORDINAL[0], ORDINAL[3]
        rows = ""
        for r in elite.itertuples():
            a, b = r.everyone / scale * 96 + 2, r.elite / scale * 96 + 2
            rows += (
                f'<div class="dm-row dm-elite"><img src="{esc(r.sprite_url)}" alt="">{mon_link(fmt, cutoffs[-1], r.smogon_pokemon, f"""<span class="dm-nm">{esc(r.display_name)}</span>""")}'
                f'<div class="dm-dumb"><u style="left:{min(a, b):.1f}%;width:{abs(a - b):.1f}%"></u><i style="left:{a:.1f}%;background:{low}"></i><i style="left:{b:.1f}%;background:{high}"></i></div>'
                f'<span class="dm-r dm-num dm-flat">{r.everyone:.1%} → <b style="color:{INK}">{r.elite:.1%}</b></span></div>'
            )
        st.html(f'<div class="dm-sub"><i class="dm-key" style="background:{low}"></i>Everyone &nbsp; <i class="dm-key" style="background:{high}"></i>Top of the ladder</div>' + rows)
    with right, st.container(border=True, key="card_duos", height="stretch"):
        st.html(heading("Pairs that go together", "Pairs on at least 3% of teams, by how much more often they appear together than their usage alone predicts."))
        st.html("".join(
            f'<div class="dm-row dm-duo" style="min-height:44px"><span class="pair"><img src="{esc(r.image_a)}" alt=""><img src="{esc(r.image_b)}" alt=""></span>'
            f'<span class="dm-nm">{esc(pretty(r.name_a))} + {esc(pretty(r.name_b))}</span><span class="dm-r dm-num dm-flat">{r.together:.1%}</span><b class="dm-r dm-num">×{r.lift:.1f}</b></div>'
            for r in duos(fmt, cutoff, month).itertuples()
        ) or '<div class="dm-sub">No pair reaches 3% of teams this month.</div>')

    read_lists(now, fmt, cutoff, month)

    # --- Teambuilding: types and speed ---
    left, right = st.columns(2, gap="medium")
    with left, st.container(border=True, key="card_types", height="stretch"):
        def per_team(df: pd.DataFrame) -> pd.Series:
            both = pd.concat([df[["type_1", "usage_rate"]].rename(columns={"type_1": "t"}), df[["type_2", "usage_rate"]].rename(columns={"type_2": "t"})])
            return both.dropna().groupby("t")["usage_rate"].sum()

        types = per_team(now).sort_values(ascending=False)
        old = per_team(format_month(fmt, cutoff, year[0])).reindex(types.index).fillna(0) if len(year) > 1 else None
        since = f" Right: change since {year[0]:%b %Y}." if old is not None else ""
        st.html(heading("Types on the average team", f"How many Pokémon of each type a team carries. Dual types count for both.{since}"))

        def type_change(t: str) -> str:
            if old is None:
                return ""
            d = types[t] - old[t]
            return '<span class="dm-flat">–</span>' if abs(d) < 0.005 else f'<span class="{"dm-up" if d > 0 else "dm-down"}">{"▲" if d > 0 else "▼"} {abs(d):.2f}</span>'

        st.html("".join(
            f'<div class="dm-row dm-type"><span><span class="dm-badge s" style="{badge_style(t)}">{t.capitalize()}</span></span>{bar(v, types.max(), TYPE_COLORS.get(t, BLUE))}'
            f'<b class="dm-r dm-num">{v:.2f}</b><span class="dm-r dm-num">{type_change(t)}</span></div>'
            for t, v in types.items()
        ))
    with right, st.container(border=True, key="card_speed", height="stretch"):
        st.html(heading("Speed tiers", "Base Speed of the 40 most used, fastest first. Hover for names. Items, abilities and EVs change the real order."))
        top40 = now.head(40)
        speeds = base_speeds(tuple(top40["smogon_pokemon"]), generation_of(fmt))
        tiers = top40.assign(speed=top40["smogon_pokemon"].map(speeds)).dropna(subset=["speed"]).sort_values(["speed", "usage_rate"], ascending=False)
        st.html('<div class="dm-speeds">' + "".join(
            f'<div class="dm-row dm-speed"><b class="dm-r dm-num">{int(speed)}</b><div style="display:flex;flex-wrap:wrap">'
            + "".join(mon_link(fmt, cutoff, r.smogon_pokemon, f'<img src="{esc(r.sprite_url)}" title="{esc(r.display_name)}: {r.usage_rate:.1%} of teams" alt="{esc(r.display_name)}">') for r in group.itertuples())
            + "</div></div>"
            for speed, group in tiers.groupby("speed", sort=False)
        ) + "</div>")

    if not fmt.startswith("gen9champions"):  # Megas have no single debut generation
        power_creep_section(fmt, cutoff, month)

    # --- Everything, as a table; a click opens that Pokémon ---
    with st.container(border=True, key="card_table"):
        st.html(heading("Every Pokémon", "Sort by any column. Click a row to open that Pokémon's page."))
        table = now[["smogon_pokemon", "usage_rank", "sprite_url", "display_name", "usage_rate", "usage_rate_change",
                     "prev_month_usage_rank", "viability_gxe_top"]].copy()
        table["usage_rate"] *= 100
        table["usage_rate_change"] *= 100
        table["rank_change"] = table["prev_month_usage_rank"] - table["usage_rank"]
        event = st.dataframe(
            table.drop(columns=["prev_month_usage_rank"]),
            hide_index=True,
            width="stretch",
            height=420,
            on_select="rerun",
            selection_mode="single-row",
            column_order=["usage_rank", "sprite_url", "display_name", "usage_rate", "usage_rate_change", "rank_change", "viability_gxe_top"],
            column_config={
                "usage_rank": st.column_config.NumberColumn("Rank", width="small"),
                "sprite_url": st.column_config.ImageColumn("", width="small"),
                "display_name": st.column_config.TextColumn("Pokémon"),
                "usage_rate": st.column_config.ProgressColumn("Usage", format="%.1f%%", min_value=0, max_value=float(table["usage_rate"].max())),
                "usage_rate_change": st.column_config.NumberColumn("Change (pp)", format="%+.1f", help="Change in usage since the month before."),
                "rank_change": st.column_config.NumberColumn("Places", format="%+d", help="Places gained (+) or lost (−) since the month before."),
                "viability_gxe_top": st.column_config.NumberColumn(
                    "Top GXE", help="Smogon's viability ceiling: the best GXE (expected win rate) of any player using it."
                ),
            },
        )
        if event.selection.rows:
            picked = table.iloc[event.selection.rows[0]]["smogon_pokemon"]
            st.switch_page(POKEMON_PAGE, query_params={"format": fmt, "cutoff": str(cutoff), "pokemon": picked})


# --- Team builder page ----------------------------------------------------------------

# --- Weird stats ----------------------------------------------------------------------
# Traits of rpt_pokemon_traits: label, a heading, and how a group reads in a sentence ({} = the value).
TRAITS = {
    "color": ("Color", "Does color matter?", "{} Pokémon"),
    "shape": ("Body shape", "Does body shape matter?", "Pokémon with the {} body shape"),
    "habitat": ("Habitat", "Does it matter where they live?", "Pokémon from the {} habitat"),
    "egg_group": ("Egg group", "Does the egg group matter?", "Pokémon in the {} egg group"),
    "gender": ("Gender ratio", "Does the gender ratio matter?", "Pokémon with the gender ratio “{}”"),
    "catch_rate": ("Catch rate", "Are hard-to-catch Pokémon better?", "Pokémon with the catch rate “{}”"),
    "hatch_time": ("Egg hatch time", "Is a slow egg worth the wait?", "Pokémon that hatch in {}"),
    "weight": ("Weight", "Does weight matter?", "Pokémon weighing {}"),
    "height": ("Height", "Does height matter?", "Pokémon standing {}"),
    "first_letter": ("First letter", "Does the first letter matter?", "Pokémon starting with {}"),
    "name_length": ("Name length", "Do short names win?", "Pokémon with {} letters in their name"),
    "status": ("Legendaries", "Are legendaries really better?", "{} Pokémon"),
}
TRAIT_NOTES = {
    "color": "The Pokédex color of the species, so a regional or Mega form counts under its species' color.",
    "habitat": "PokeAPI only lists habitats for species from Gens 1 to 3, so newer Pokémon are left out. “Rare” is mostly legendaries.",
    "egg_group": "A Pokémon can be in two egg groups and then counts in both.",
    "catch_rate": "From 3 (hardest to catch) to 255 (easiest).",
    "hatch_time": "In egg cycles, the games' unit for how long an egg takes to hatch.",
    "weight": "Weight of the species' most used form.",
    "height": "Height of the species' most used form.",
    "name_length": "Letters and digits in the species' name.",
}
# Pokédex colors as bar colors (white is drawn light grey, to show up on a white page).
DEX_COLORS = {
    "Black": "#3b3f48", "Blue": "#3f7fe0", "Brown": "#96683c", "Gray": "#8f97a3", "Green": "#3fa35a",
    "Pink": "#f08cb4", "Purple": "#8a57c4", "Red": "#e04a43", "White": "#cfd6e0", "Yellow": "#efc02f",
}


@st.cache_data(ttl=CACHE_TTL)
def trait_usage(fmt: str, cutoff: int, months: tuple) -> pd.DataFrame:
    """One row per species and trait value, with the species' average usage over these months.

    A species' forms are added up and shown as its most used one: they share almost every trait,
    so counting all 17 Arceus types separately would let one species decide a group. The pool is every
    fully evolved Pokémon anyone used (at any rating); in Little Cup, where those aren't allowed, everyone.
    """
    return with_pretty_names(query(
        """
        with forms as (
            select p.species_name as species, u.smogon_pokemon, any_value(p.display_name) as display_name, any_value(g.sprite_url) as sprite_url,
                   coalesce(sum(u.usage_rate) filter (where u.cutoff = ?), 0) / ? as usage
            from presentation.rpt_format_usage_monthly u join presentation.rpt_pokemon p using (smogon_pokemon)
            join presentation.rpt_pokemon_generations g on g.smogon_pokemon = u.smogon_pokemon and g.generation_id = ?
            where u.format = ? and u.cutoff in (0, ?) and u.month between ? and ? and (g.is_fully_evolved or ?)
            group by p.species_name, u.smogon_pokemon
        ),
        species as (
            select species, sum(usage) as usage, arg_max(smogon_pokemon, (usage, smogon_pokemon)) as smogon_pokemon,
                   arg_max(display_name, (usage, smogon_pokemon)) as display_name, arg_max(sprite_url, (usage, smogon_pokemon)) as sprite_url
            from forms group by species
        )
        select s.*, t.trait, t.value, t.sort_order
        from species s join presentation.rpt_pokemon_traits t using (smogon_pokemon)
        order by s.usage desc, s.species
        """,
        [cutoff, len(months), generation_of(fmt), fmt, cutoff, months[0], months[-1], fmt.endswith("lc")],
    ))


@st.cache_data(ttl=CACHE_TTL)
def trait_results(fmt: str, cutoff: int, months: tuple) -> dict:
    """{trait: (groups, luck)} for every trait. Cached: each one is a few thousand shuffles."""
    df = trait_usage(fmt, cutoff, months)
    return {t: ws.compare_groups(df[df["trait"] == t]) for t in TRAITS}


def in_words(trait: str, value: str) -> str:
    """'Pink' -> 'Pink Pokémon', 'Under 10 kg' -> 'Pokémon weighing under 10 kg'."""
    phrase = TRAITS[trait][2]
    keep = phrase.startswith("{}") or trait in ("first_letter", "egg_group", "gender", "catch_rate")
    return phrase.format(value if keep else value.lower() if trait in ("shape", "habitat") else value[0].lower() + value[1:])


def weird_page() -> None:
    st.html(CSS)
    title, c1, c2, c3 = st.columns([2.1, 1.5, 1.1, 1.3], vertical_alignment="bottom")
    with title:
        masthead("Pokédex trivia against real usage: does it matter if it's pink?")
    fmt, cutoff = pick_format_and_cutoff(c1, c2)
    with c3:
        trait = st.selectbox("Trait", list(TRAITS), key=start_at("trait", TRAITS, st.query_params.get("trait")), format_func=lambda t: TRAITS[t][0])
    st.query_params.from_dict({"format": fmt, "cutoff": str(cutoff), "trait": trait})

    months = tuple(months_for(fmt, cutoff)[-12:])
    period = f"{months[0]:%b %Y} to {months[-1]:%b %Y}" if len(months) > 1 else f"{months[0]:%b %Y}"
    everyone = trait_usage(fmt, cutoff, months)
    results = trait_results(fmt, cutoff, months)
    groups, luck = results[trait]
    mine = everyone[everyone["trait"] == trait]
    label, question, _ = TRAITS[trait]

    with st.container(border=True, key="card_answer"):
        if groups.empty:
            st.html(heading(question, f"Too few Pokémon in {format_label(fmt)} to compare: every group needs at least {ws.MIN_GROUP}."))
        else:
            best, worst = groups.loc[groups["average"].idxmax()], groups.loc[groups["average"].idxmin()]
            star = mine[mine["value"] == best["value"]].iloc[0]
            # How much of the winning group's total comes from its most used Pokémon.
            total = best["average"] * best["n"]
            st.html(
                f'<div class="dm-eyebrow">{esc(question)} · {esc(format_label(fmt))}, {esc(cutoff_words(cutoff))}, {period}</div>'
                f'<div class="dm-verdict">{esc(in_words(trait, best["value"]))} get used {best["index"]:.1f}× as much as average. '
                f'{esc(in_words(trait, worst["value"]))}: {worst["index"]:.1f}×.</div>'
                f'<div><b>{ws.verdict(luck)}.</b> Dealing the same usage out at random gives gaps this big {"less than 0.1%" if luck < 0.001 else f"{luck:.1%}"} of the time. '
                f'{esc(star["display_name"])} alone makes up {star["usage"] / total:.0%} of the top group\'s usage.</div>'
            )

    left, right = st.columns([1.35, 1], gap="medium")
    with left, st.container(border=True, key="card_groups", height="stretch"):
        st.html(heading("Legendaries against the rest" if trait == "status" else f"Usage by {label.lower()}", f"Average share of teams per Pokémon, how that compares with the average Pokémon, how many Pokémon are in the group, and its most used ones. {TRAIT_NOTES.get(trait, '')}"))
        top, rows = groups["average"].max(), ""
        for r in groups.itertuples():
            mons = "".join(
                mon_link(fmt, cutoff, m.smogon_pokemon, f'<img src="{esc(m.sprite_url)}" alt="{esc(m.display_name)}" title="{esc(m.display_name)}: {m.usage:.1%}">')
                for m in mine[(mine["value"] == r.value) & (mine["usage"] > 0)].head(5).itertuples()
            )
            color = DEX_COLORS.get(r.value, BLUE) if trait == "color" else BLUE
            rows += (
                f'<div class="dm-row dm-weird"><span><span class="dm-nm">{esc(r.value)}</span><span class="dm-flat" style="font-size:.76rem">{r.n} Pokémon</span></span>'
                f'{bar(r.average, top, color)}<b class="dm-r dm-num">{r.average:.2%}</b><span class="dm-r dm-num dm-flat">{r.index:.1f}×</span><div class="mons">{mons}</div></div>'
            )
        st.html(rows)
        hidden = mine["value"].nunique() - len(groups)
        if hidden and not groups.empty:
            st.caption(f"{hidden} group{'s' if hidden > 1 else ''} with fewer than {ws.MIN_GROUP} Pokémon left out.")
    with right, st.container(border=True, key="card_traits", height="stretch"):
        st.html(heading("Every trait, strongest pattern first", "Each trait's most used group, and whether its gaps look like more than luck. Click one to open it."))
        rows = ""
        for t, (g, p) in sorted(results.items(), key=lambda item: item[1][1]):
            if g.empty:
                continue
            b = g.loc[g["average"].idxmax()]
            link = esc("?" + urlencode({"format": fmt, "cutoff": cutoff, "trait": t}))
            rows += (
                f'<a class="dm-link" href="{link}" target="_self"><div class="dm-row dm-trait{" on" if t == trait else ""}"><span class="dm-nm">{esc(TRAITS[t][0])}</span>'
                f'<span class="dm-num">{esc(b["value"])}, {b["index"]:.1f}×</span><span class="dm-r {"dm-up" if p < 0.01 else "dm-flat"}" style="font-size:.8rem">{ws.verdict(p)}</span></div></a>'
            )
        st.html(rows)
        st.caption(f"With {len(TRAITS)} traits to try, one can easily look special by chance. And a real pattern isn't a cause: "
                   "legendaries are hard to catch, and they also have high stats.")


def add_to_team(mon: str) -> None:
    st.session_state["team"] = [*st.session_state.get("team", []), mon][: tb.TEAM_SIZE]


def and_list(items: list) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def suggestion_reasons(mon: str, team: list, members, lift, edge, problems, exposed, defence, fill, lacking) -> list[str]:
    """Why this Pokémon, in words, from the same numbers the score uses."""
    name = members["display_name"]
    reasons = []
    handles = [name[t] for t in problems if t != mon and edge.at[mon, t] >= 0.03][:3]
    if handles:
        reasons.append(f"Has the upper hand against {and_list(handles)}")
    if mon in lift.index:
        best = lift.loc[mon, team].astype(float)
        if best.max() >= 1.2:
            reasons.append(f"Paired with {name[best.idxmax()]} {best.max():.1f}× as often as popularity explains")
    resists = [t.capitalize() for t in exposed if defence.at[mon, t] < 1][:4]
    if resists:
        reasons.append(f"Resists {and_list(resists)}")
    brings = [r for r in lacking if fill.at[mon, r] >= tb.FILLED]
    if brings:
        reasons.append(f"Adds a missing role: {and_list([b if b in ('Stealth Rock', 'Spikes') else b.lower() for b in brings])}")
    shared = [t.capitalize() for t in exposed if defence.at[mon, t] > 1][:3]
    if shared:
        reasons.append(f"But also weak to {and_list(shared)}")
    return reasons


def team_page() -> None:
    st.html(CSS)
    url = st.query_params
    title, c1, c2, c3 = st.columns([2.1, 1.3, 1.1, 1.5], vertical_alignment="bottom")
    with title:
        masthead("Start from a favorite, get a team around it")
    fmt, cutoff = pick_format_and_cutoff(c1, c2, team_formats())
    with c3:
        rare = st.selectbox(
            "Suggest", ["Proven picks", "Rarer picks too"],
            help="Proven: on at least 3% of teams. Rarer: down to 1%.",
        ) == "Rarer picks too"
    members, pairs, chart = team_data(fmt, cutoff)

    # The URL fills the first visit; after that the widget's own state wins. Names that don't
    # exist in the chosen format are dropped, or the multiselect would refuse to draw.
    if "team" not in st.session_state:
        st.session_state["team"] = url.get("team", "dragonite").split(",")
    seen, team = set(), []
    for mon in st.session_state["team"]:
        if mon in members.index and members.at[mon, "species_name"] not in seen:
            seen.add(members.at[mon, "species_name"])
            team.append(mon)
    st.session_state["team"] = team[: tb.TEAM_SIZE]
    team = st.multiselect("Your team", members.index, key="team", max_selections=tb.TEAM_SIZE,
                          format_func=lambda m: members.at[m, "display_name"], placeholder="Pick your favorite Pokémon")
    st.query_params.from_dict({"format": fmt, "cutoff": str(cutoff), "team": ",".join(team)})
    if not team:
        st.info("Pick one Pokémon to start: any one will do, even one nobody uses.")
        return

    st.html('<div class="dm-team">' + "".join(
        mon_link(fmt, cutoff, m, f'<div class="dm-mem" style="{tint(tb.types_of(members.loc[m]))}"><img src="{esc(members.at[m, "artwork_url"])}" alt=""><span class="dm-nm">{esc(members.at[m, "display_name"])}</span>'
                 + "".join(f'<span class="dm-badge s" style="{badge_style(t)};margin:4px 2px 0">{t.capitalize()}</span>' for t in tb.types_of(members.loc[m])) + "</div>")
        for m in team
    ) + '<div class="dm-mem empty">Open slot</div>' * (tb.TEAM_SIZE - len(team)) + "</div>")

    thin = [m for m in team if members.at[m, "teams"] < 500]
    borrowed = [m for m in team if members.at[m, "data_cutoff"] != cutoff and m not in thin]
    names = members["display_name"]
    if thin:
        st.warning(f"Little data on {and_list([names[m] for m in thin])} in {format_label(fmt)}: suggestions lean mostly on types and roles.")
    if borrowed:
        st.caption(f"{and_list([names[m] for m in borrowed])}: too rare at the {cutoff} cutoff, so this uses games at all ratings.")

    defence = tb.defence_table(members, chart)
    edge, known = tb.edges(members, pairs, defence)
    answers = tb.team_answers(team, edge, members["usage_rate"])
    problems = answers[(answers["best"] < 0)].head(8)
    balance = tb.type_balance(team, defence)
    exposed = balance[balance["weak"] > balance["resist"]].sort_values(["weak", "resist"], ascending=[False, True]).index.tolist()
    roles = tb.roles_for(generation_of(fmt))
    fill = tb.role_fill(members, roles)
    team_fill = fill.loc[team].max()
    lacking = [r for r in roles if team_fill[r] < tb.FILLED]

    if len(team) < tb.TEAM_SIZE:
        ranked = tb.suggest(team, members, pairs, chart, 0.01 if rare else 0.03, roles).head(5)
        lift = pairs[pairs["smogon_pokemon"].isin(team)].pivot(index="other_pokemon", columns="smogon_pokemon", values="teammate_lift")
        with st.container(border=True, key="card_suggest"):
            st.html(heading("Who should join", "The bars compare each one with every other candidate. It's a guide to what fits, not a prediction of wins."))
            for mon, r in ranked.iterrows():
                body, button = st.columns([7, 1], vertical_alignment="center")
                reasons = suggestion_reasons(mon, team, members, lift, edge, problems.index, exposed, defence, fill, lacking)
                parts = "".join(f'<div class="dm-part"><span>{k.capitalize()}</span>{bar(r[k], 1)}</div>' for k in tb.WEIGHTS)
                body.html(
                    f'<div class="dm-sug"><img src="{esc(members.at[mon, "sprite_url"])}" alt=""><div>{mon_link(fmt, cutoff, mon, f"""<b class="dm-nm">{esc(names[mon])}</b>""")}'
                    f'<ul>{"".join(f"<li>{esc(x)}</li>" for x in reasons) or "<li>A solid all-round fit</li>"}</ul></div><div class="parts">{parts}</div></div>'
                )
                button.button("Add", key=f"add_{mon}", on_click=add_to_team, args=(mon,), width="stretch")

    left, right = st.columns(2, gap="medium")
    with left, st.container(border=True, key="card_holes", height="stretch"):
        st.html(heading("Biggest holes", "Popular Pokémon that nobody on the team has the upper hand against, biggest problems first."))
        st.html("".join(
            f'<div class="dm-row dm-hole"><img src="{esc(members.at[t, "sprite_url"])}" alt="">{mon_link(fmt, cutoff, t, f"""<span class="dm-nm">{esc(names[t])}</span>""")}'
            f'<span class="dm-r dm-flat">{f"best answer: {esc(names[r.answer])}" if len(team) > 1 else ""}{"" if known.at[r.answer, t] else " (from types)"}</span></div>'
            for t, r in problems.head(6).iterrows()
        ) or '<div class="dm-sub">None by this measure: someone on the team does well against each common Pokémon. They may still struggle to switch in safely.</div>')
    with right, st.container(border=True, key="card_balance", height="stretch"):
        st.html(heading("Types and roles", "Attacking types that hit more of the team than resist them, and jobs nobody does yet. Abilities like Levitate aren't counted."))
        st.html("".join(
            f'<div class="dm-row" style="grid-template-columns:90px 1fr"><span><span class="dm-badge s" style="{badge_style(t)}">{t.capitalize()}</span></span>'
            f'<span class="dm-flat">{int(balance.at[t, "weak"])} weak, {int(balance.at[t, "resist"])} resist</span></div>' for t in exposed[:6]
        ) or '<div class="dm-sub">No type hits more of the team than resists it.</div>')
        st.html('<div class="dm-eyebrow" style="margin:12px 0 4px">Roles</div>' + "".join(
            f'<div class="dm-row" style="grid-template-columns:22px 1fr;min-height:30px"><b class="{"dm-up" if r not in lacking else "dm-flat"}">{"✓" if r not in lacking else "–"}</b>'
            f'<span>{r}{"" if r in lacking else f""" <span class="dm-flat">({esc(names[fill.loc[team, r].idxmax()])})</span>"""}</span></div>' for r in roles
        ))


# --- Scout page -----------------------------------------------------------------------

@st.cache_data(ttl=CACHE_TTL)
def scout_sets(fmt: str, cutoff: int, month, mons: tuple) -> dict:
    """{category: rows} of these Pokémon's most common choices that month, plus their spreads."""
    out = {}
    for category, n in (("Moves", 6), ("Items", 3), ("Abilities", 2), ("Tera types", 3)):
        cfg = CATEGORIES[category]
        out[category] = query(
            f"""
            select smogon_pokemon as mon, {cfg['name']} as thing, usage_share as share
            from presentation.{cfg['table']}
            where format = ? and cutoff = ? and month = ? and list_contains(?, smogon_pokemon) and {cfg['rank']} <= {n}
            order by mon, {cfg['rank']}
            """,
            [fmt, cutoff, month, list(mons)],
        )
    out["scarf"] = query(
        """
        select smogon_pokemon as mon, usage_share as share from presentation.rpt_pokemon_items_monthly
        where format = ? and cutoff = ? and month = ? and list_contains(?, smogon_pokemon) and item_name = 'choice-scarf'
        """,
        [fmt, cutoff, month, list(mons)],
    )
    out["spreads"] = query(
        """
        select smogon_pokemon as mon, nature_name, ev_spe, usage_share from presentation.rpt_pokemon_spreads_monthly
        where format = ? and cutoff = ? and month = ? and list_contains(?, smogon_pokemon) order by mon, spread_rank
        """,
        [fmt, cutoff, month, list(mons)],
    )
    return out


def read_pasted(members_index: tuple) -> None:
    """The "Read team" button: put the pasted Pokémon into the opponent's list."""
    found, unknown = sc.parse_team(st.session_state.get("pasted", ""), members_index)
    if found:
        st.session_state["opp"] = found[: tb.TEAM_SIZE]
    st.session_state["paste_note"] = (len(found), unknown)


def keep_legal(mons: list, members: pd.DataFrame) -> list:
    """Only Pokémon this format has, one per species (Species Clause), six at most."""
    seen, team = set(), []
    for mon in mons:
        if mon in members.index and members.at[mon, "species_name"] not in seen:
            seen.add(members.at[mon, "species_name"])
            team.append(mon)
    return team[: tb.TEAM_SIZE]


def shares(df: pd.DataFrame, least: float = 0.05) -> str:
    """'Leftovers 41%, Heavy Duty Boots 22%'; always at least the first one."""
    kept = df[(df["share"] >= least) | (df.index == df.index.min())]
    return ", ".join(f'{esc(pretty(r.thing))} <span class="dm-flat dm-num">{r.share:.0%}</span>' for r in kept.itertuples())


def versus(row: pd.Series, real: pd.Series, members: pd.DataFrame) -> str:
    """The opposing team as small sprites, underlined blue (good for us), red (bad) or grey (even)."""
    out = ""
    for mon, edge in row.items():
        kind = "good" if edge >= sc.CLEAR else "bad" if edge <= -sc.CLEAR else "even"
        name = members.at[mon, "display_name"]
        out += (f'<span class="{kind}{"" if real[mon] else " guess"}" title="{esc(name)}: {kind}{"" if real[mon] else " (estimated from types)"}">'
                f'<img src="{esc(members.at[mon, "sprite_url"])}" alt="{esc(name)}: {kind}"></span>')
    return f'<div class="dm-vs">{out}</div>'


def scout_page() -> None:
    st.html(CSS)
    url = st.query_params
    title, c1, c2 = st.columns([2.6, 1.3, 1.1], vertical_alignment="bottom")
    with title:
        masthead("Enter their team, see what they're probably running")
    fmt, cutoff = pick_format_and_cutoff(c1, c2, team_formats())
    members, pairs, chart = team_data(fmt, cutoff)
    names = members["display_name"]

    # The URL fills the first visit, then the widgets' own state wins (as on the team builder). Coming back from
    # another page, the last teams return: retyping six names would be a pain. With no team, or one that doesn't exist in a newly picked format, show the six most used Pokémon as an example.
    prefs = st.session_state["prefs"]
    if "opp" not in st.session_state:
        st.session_state["opp"] = [m for m in url.get("opp", "").split(",") if m] or prefs.get("opp") or list(members.index[:6])
    if "mine" not in st.session_state:
        st.session_state["mine"] = [m for m in url.get("mine", "").split(",") if m] or prefs.get("mine", [])
    legal = keep_legal(st.session_state["opp"], members)
    if st.session_state["opp"] and not legal:
        legal = keep_legal(list(members.index[:12]), members)
    st.session_state["opp"] = legal
    st.session_state["mine"] = keep_legal(st.session_state["mine"], members)

    left, right = st.columns(2, gap="medium")
    with left:
        theirs = st.multiselect("Their team", members.index, key="opp", max_selections=tb.TEAM_SIZE, format_func=names.get, placeholder="Add their Pokémon")
    with right:
        mine = st.multiselect("Your team (optional)", members.index, key="mine", max_selections=tb.TEAM_SIZE, format_func=names.get,
                              placeholder="Add yours to compare the two")
    with st.expander("Paste their team instead"):
        st.text_area("Team preview or list", key="pasted", height=100, placeholder="Great Tusk / Kingambit / Ogerpon-Wellspring / ...",
                     help="Reads Pokémon Showdown's team preview line, a team export, or names separated by commas.")
        st.button("Read team", on_click=read_pasted, args=(tuple(members.index),))
        if "paste_note" in st.session_state:
            count, unknown = st.session_state.pop("paste_note")
            if unknown:
                st.warning(f"Not found in {format_label(fmt)}: {', '.join(unknown[:8])}.")
            elif not count:
                st.warning("No Pokémon names found in that text.")
    prefs.update(opp=theirs, mine=mine)
    st.query_params.from_dict({"format": fmt, "cutoff": str(cutoff), "opp": ",".join(theirs), **({"mine": ",".join(mine)} if mine else {})})
    if not theirs:
        st.info("Add at least one of their Pokémon to start.")
        return

    # A Pokémon too rare at this cutoff has data_cutoff 0: its numbers come from games at all ratings.
    month = members["month"].iloc[0]
    both = list(dict.fromkeys(theirs + mine))
    by_cutoff = [scout_sets(fmt, int(c), month, tuple(g.index)) for c, g in members.loc[both].groupby("data_cutoff")]
    sets = {k: pd.concat([s[k] for s in by_cutoff], ignore_index=True) for k in by_cutoff[0]}

    def of(kind: str, mon: str) -> pd.DataFrame:
        return sets[kind][sets[kind]["mon"] == mon].reset_index(drop=True)

    level = 5 if fmt.endswith("lc") else 100
    speeds = {m: sc.speed_range(of("spreads", m), members.at[m, "speed"], level) for m in both}
    scarf = sets["scarf"].set_index("mon")["share"].to_dict()

    thin = [names[m] for m in theirs if members.at[m, "teams"] < 100]
    if thin:
        st.warning(f"Few teams used {and_list(thin)} in {format_label(fmt)} last month, so treat those sets as rough guesses.")
    borrowed = [names[m] for m in theirs if members.at[m, "data_cutoff"] != cutoff]
    if borrowed:
        st.caption(f"{and_list(borrowed)}: too rare at the {cutoff} cutoff, so this uses games at all ratings.")

    defence = tb.defence_table(members, chart)
    pool = [m for m in pairs["other_pokemon"].unique() if members.at[m, "usage_rate"] >= READ_MIN_USAGE]
    field, field_real = sc.matchup_grid(pool, theirs, members, pairs, defence)

    # --- What each one is probably running ---
    cards = ""
    for m in theirs:
        speed, facts = speeds[m], [("Moves", shares(of("Moves", m)))]
        facts.append(("Item", shares(of("Items", m), 0.1)))
        if not of("Tera types", m).empty:
            facts.append(("Tera", shares(of("Tera types", m), 0.1)))
        facts.append(("Ability", shares(of("Abilities", m), 0.1)))
        if speed:
            facts.append(("Speed", f'{speed["usual"]} <span class="dm-flat dm-num">{speed["usual_share"]:.0%}</span>'))
        # Only matchups with real data: a guess from types isn't worth naming here.
        beats = field[m][field_real[m] & (field[m] >= sc.CLEAR)].nlargest(3)
        if not beats.empty:
            facts.append(("Loses to", ", ".join(mon_link(fmt, cutoff, b, esc(names[b])) for b in beats.index)))
        cards += (
            f'<div class="dm-scout" style="{tint(tb.types_of(members.loc[m]))}"><div class="top"><img src="{esc(members.at[m, "sprite_url"])}" alt=""><div>'
            f'{mon_link(fmt, cutoff, m, f"""<b class="dm-nm" style="font-size:1.05rem">{esc(names[m])}</b>""")}'
            + "".join(f'<span class="dm-badge s" style="{badge_style(t)};margin-right:4px">{t.capitalize()}</span>' for t in tb.types_of(members.loc[m]))
            + "</div></div>" + "".join(f'<div class="dm-fact"><span>{label}</span><span>{text}</span></div>' for label, text in facts if text) + "</div>"
        )
    with st.container(border=True, key="card_sets"):
        st.html(heading("What they're probably running", (
            f"The most common choices in {format_label(fmt)}, {month:%B %Y}, {cutoff_words(cutoff)}. Each percentage stands alone: Smogon doesn't publish which "
            "items go with which moves. “Loses to” lists common Pokémon that most often KO it or force it out."
        )) + f'<div class="dm-scouts">{cards}</div>')

    left, right = st.columns(2, gap="medium")
    # --- Who moves first ---
    with left, st.container(border=True, key="card_order", height="stretch"):
        st.html(heading("Who's faster", "Each one's most common Speed, and the range most sets fall in. Abilities, boosts and other items aren't counted."
                        + (" Yours are shaded." if mine else "")))
        order = sorted([(m, "mine") for m in mine if speeds[m]] + [(m, "") for m in theirs if speeds[m]], key=lambda x: -speeds[x[0]]["usual"])
        rows = '<div class="dm-row dm-order dm-flat" style="font-size:.76rem"><span></span><span></span><span class="dm-r">Usual</span><span class="dm-r">Range</span></div>'
        for m, side in order:
            s, with_scarf = speeds[m], scarf.get(m, 0)
            note = f'<span class="dm-flat dm-num" style="font-size:.76rem">{int(s["high"] * sc.SCARF)} with Choice Scarf ({with_scarf:.0%} hold it)</span>' if with_scarf >= 0.03 else ""
            rows += (
                f'<div class="dm-row dm-order {side}"><img src="{esc(members.at[m, "sprite_url"])}" alt=""><span><span class="dm-nm">{esc(names[m])}</span>{note}</span><b class="dm-r dm-num">{s["usual"]}</b>'
                f'<span class="dm-r dm-num dm-flat">{s["low"]}{"" if s["low"] == s["high"] else f"–{s['high']}"}</span></div>'
            )
        st.html(rows)

    # --- Who does well against them ---
    with right, st.container(border=True, key="card_answers", height="stretch"):
        key = ("Underlined blue: usually has the upper hand. Red: usually loses out. Grey: about even. "
               "Faded: they rarely met, so it's estimated from types. This measures KOs and forced switches, not wins.")
        if mine:
            grid, real = sc.matchup_grid(mine, theirs, members, pairs, defence)
            st.html(heading("Your team against theirs", key))
            ranked = grid.loc[grid.mean(axis=1).sort_values(ascending=False).index]
        else:
            st.html(heading("Good picks against this team", key))
            taken = {members.at[m, "species_name"] for m in theirs}
            fresh = [m for m in pool if members.at[m, "species_name"] not in taken]
            grid, real = field.loc[fresh], field_real.loc[fresh]
            ranked = grid.loc[sc.rank_answers(grid, real).index[:8]]
        st.html("".join(
            f'<div class="dm-row dm-answer"><img src="{esc(members.at[m, "sprite_url"])}" alt="">{mon_link(fmt, cutoff, m, f"""<span class="dm-nm">{esc(names[m])}</span>""")}'
            f'{versus(ranked.loc[m], real.loc[m], members)}</div>' for m in ranked.index
        ))
        if mine:
            open_threats = [names[t] for t in theirs if grid[t].max() < sc.CLEAR]
            if open_threats:
                st.html(f'<div class="dm-sub" style="margin-top:10px"><b>Play carefully around {esc(and_list(open_threats))}:</b> nobody on your team clearly has the upper hand.</div>')

    # --- The team as a whole ---
    generation = generation_of(fmt)
    balance = tb.type_balance(theirs, defence)
    hits = balance[balance["weak"] > balance["resist"]].sort_values(["weak", "resist"], ascending=[False, True]).head(5)
    jobs = {"Stealth Rock": "rocks_share", "Spikes": "spikes_share", "Hazard removal": "removal_share", "Pivoting moves": "pivot_share"}
    if generation < 4:  # Stealth Rock and U-turn didn't exist yet
        jobs = {k: v for k, v in jobs.items() if k in ("Spikes", "Hazard removal")}
    with st.container(border=True, key="card_team"):
        st.html(heading("Their team as a whole", "Attacking types that hit more of them than resist it, and who might do which job. Abilities and Terastallization aren't counted."))
        left, right = st.columns(2, gap="large")
        left.html('<div class="dm-eyebrow">Good attacking types</div>' + ("".join(
            f'<div class="dm-row" style="grid-template-columns:90px 1fr"><span><span class="dm-badge s" style="{badge_style(t)}">{t.capitalize()}</span></span>'
            f'<span class="dm-flat">{int(r.weak)} weak, {int(r.resist)} resist</span></div>' for t, r in hits.iterrows()
        ) or '<div class="dm-sub">No type hits more of the team than resists it.</div>'))
        rows = ""
        for job, column in jobs.items():
            who = members.loc[theirs, column]
            who = who[who >= 0.05].sort_values(ascending=False)
            rows += (f'<div class="dm-row" style="grid-template-columns:120px 1fr"><b>{job}</b><span>'
                     + (", ".join(f'{esc(names[m])} <span class="dm-flat dm-num">{v:.0%}</span>' for m, v in who.items()) or '<span class="dm-flat">Unlikely</span>') + "</span></div>")
        right.html('<div class="dm-eyebrow">Who does what</div>' + rows)


# --- App ------------------------------------------------------------------------------

st.set_page_config(page_title="Dowsing Machine", page_icon=":material/insights:", layout="wide")

if not DB_PATH.startswith("md:") and not os.path.exists(DB_PATH):
    st.error(f"Database not found at `{DB_PATH}`. Run the loaders and `dbt build` first.")
    st.stop()

# The Pokémon page stays the default (at the root URL), so existing shared links still work.
POKEMON_PAGE = st.Page(pokemon_page, title="Pokémon", icon=":material/search:", default=True)
OVERVIEW_PAGE = st.Page(overview_page, title="Format overview", icon=":material/leaderboard:", url_path="format")
TEAM_PAGE = st.Page(team_page, title="Team builder", icon=":material/groups:", url_path="team")
WEIRD_PAGE = st.Page(weird_page, title="Weird stats", icon=":material/casino:", url_path="weird")
SCOUT_PAGE = st.Page(scout_page, title="Scout", icon=":material/visibility:", url_path="scout")
page = st.navigation([POKEMON_PAGE, OVERVIEW_PAGE, TEAM_PAGE, SCOUT_PAGE, WEIRD_PAGE], position="top")
# On a new page, forget the last page's widgets, so start_at() reads the URL (or the last format and cutoff)
# again. Streamlit would otherwise reset the ones both pages share to their first option.
if st.session_state.get("page") != page.title:
    st.session_state["page"] = page.title
    for key in ("format", "cutoff", "pokemon", "show", "top", "view", "month", "trait"):
        st.session_state.pop(key, None)
page.run()
