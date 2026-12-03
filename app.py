"""Dowsing Machine: pick a Pokémon, see how its sets changed month by month; or look at a
whole format's month: who is used most, who is rising and who is falling.

Run from the repo root:
    .venv/Scripts/streamlit.exe run app.py

Reads only the `presentation.rpt_*` tables that dbt builds, through parameterized
queries (no user-written SQL), on a read-only DuckDB connection.
"""

import os
import re

import altair as alt
import duckdb
import pandas as pd
import streamlit as st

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
# One blue, light to dark: magnitude (heatmap) and ordered things (rating cutoffs). The
# ordered ramp starts at a step that still stands out from the white background.
SEQUENTIAL = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
ORDINAL = ["#84b9f3", "#338ced", "#1b64be", "#0e3d7e"]
# Up and down (risers and fallers): two opposite hues, no third colour for "no change".
RISE, FALL = "#257de0", "#ec4647"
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

CSS = """
<style>
.dm-brand {font-family: 'Space Grotesk', sans-serif; font-weight: 700; font-size: 1.9rem; line-height: 1.1; margin: 0}
.dm-tagline {color: #5b6577; font-size: 0.95rem; margin: 0.15rem 0 0.4rem}
.dm-name {font-family: 'Space Grotesk', sans-serif; font-weight: 700; font-size: 2.3rem; line-height: 1.05; margin-bottom: 0.4rem}
.dm-eyebrow {text-transform: uppercase; letter-spacing: 0.08em; font-size: 0.72rem; font-weight: 600; color: #5b6577}
.dm-badge {display: inline-block; padding: 2px 12px; border-radius: 999px; font-size: 0.8rem; font-weight: 600; margin-right: 4px}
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
    rest = fmt.removeprefix("gen9")
    game = "Gen 9"
    if rest.startswith("champions"):
        rest, game = rest.removeprefix("champions"), "Champions"
    vgc = re.fullmatch(r"vgc(\d{4})(?:reg(?:ulation)?([a-z]+)|series(\d))", rest)
    if vgc:
        year, reg, series = vgc.groups()
        return f"{game} VGC {year} " + (f"Reg {'-'.join(reg.upper())}" if reg else f"Series {series}")
    return f"{game} {rest.capitalize() if rest == 'ubers' else rest.upper()}"


def index_of(options, value, default: int) -> int:
    options = list(options)
    return options.index(value) if value in options else default


def type_badges(types) -> str:
    def ink(hex_color: str) -> str:
        # Dark text on light badges (Electric, Ice...), white on the rest.
        r, g, b = (int(hex_color[i : i + 2], 16) for i in (1, 3, 5))
        return INK if 0.299 * r + 0.587 * g + 0.114 * b > 165 else "#ffffff"

    return "".join(
        f'<span class="dm-badge" style="background:{TYPE_COLORS.get(t, "#888")};color:{ink(TYPE_COLORS.get(t, "#888888"))}">'
        f"{t.capitalize()}</span>"
        for t in types if isinstance(t, str)
    )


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


def query(sql: str, params: list) -> pd.DataFrame:
    # A cursor per query: Streamlit serves each browser session on its own thread, and a
    # DuckDB connection object shouldn't be shared across threads, while cursors can.
    return connection().cursor().execute(sql, params).df()


@st.cache_data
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


@st.cache_data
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


@st.cache_data
def pokemon_info(mon: str) -> dict:
    """Display name, types, base stats and images for the header (one row of rpt_pokemon)."""
    df = query("select * from presentation.rpt_pokemon where smogon_pokemon = ?", [mon])
    return df.iloc[0].to_dict() if not df.empty else {}


@st.cache_data
def months_for(fmt: str, cutoff: int) -> list:
    df = query(
        """
        select distinct month from presentation.rpt_format_usage_monthly
        where format = ? and cutoff = ? order by month
        """,
        [fmt, cutoff],
    )
    return list(df["month"])


@st.cache_data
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


@st.cache_data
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


@st.cache_data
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


@st.cache_data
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
    st.markdown(f'<div class="dm-brand">Dowsing Machine</div><div class="dm-tagline">{tagline}</div>', unsafe_allow_html=True)


def pick_format_and_cutoff(col_format, col_cutoff) -> tuple[str, int]:
    """Format and rating cutoff dropdowns. The URL wins; otherwise the last choice made
    on either page, so switching pages keeps the format."""
    fmts = formats()
    url, prefs = st.query_params, st.session_state.setdefault("prefs", {})
    with col_format:
        fmt = st.selectbox(
            "Format",
            fmts["format"],
            index=index_of(fmts["format"], url.get("format") or prefs.get("format"), index_of(fmts["format"], "gen9ou", 0)),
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
            index=index_of(cutoffs, wanted, max(len(cutoffs) - 2, 0)),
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


def sprite_bars(df: pd.DataFrame, label: str, value: str, sort: list, color, text: str, height_per_row: int = 30,
                image: str | None = None, tooltip=None, domain=None) -> alt.LayerChart:
    """Horizontal bars, one row per thing, with an optional sprite/icon between the name
    and the bar, and the value written at the end of each bar."""
    y = alt.Y(f"{label}:N", sort=sort, title=None,
              axis=alt.Axis(ticks=False, domain=False, labelPadding=38 if image else 6, labelFontSize=13, labelLimit=180,
                                minExtent=230 if image else 0))
    x = alt.X(f"{value}:Q", title=None, axis=None, scale=alt.Scale(domain=domain) if domain else alt.Undefined)
    base = alt.Chart(df).encode(y=y)
    bars = base.mark_bar(cornerRadiusEnd=4, height=max(height_per_row - 10, 8)).encode(x=x, color=color, tooltip=tooltip or alt.Undefined)
    labels = base.mark_text(align="left", dx=6, fontSize=12, color=MUTED).encode(x=x, text=f"{text}:N")
    layers = [bars, labels]
    if image:
        layers.append(base.mark_image(width=30, height=30).encode(url=f"{image}:N", x=alt.value(-18)))
    return alt.layer(*layers).properties(height=height_per_row * len(sort))


# --- Pokémon page ---------------------------------------------------------------------

SHOW_SLUGS = {name: name.split()[0].lower() for name in CATEGORIES}  # "Tera types" -> "tera"


def base_stats_chart(info: dict) -> alt.LayerChart:
    df = pd.DataFrame({"stat": list(STATS.values()), "value": [int(info[c]) for c in STATS], "max": 255})
    base = alt.Chart(df).encode(
        y=alt.Y("stat:N", sort=list(STATS.values()), title=None,
                axis=alt.Axis(ticks=False, domain=False, labelFontSize=12, labelColor=MUTED, labelPadding=6)),
        x=alt.X("value:Q", scale=alt.Scale(domain=[0, 255]), axis=None),
    )
    # A faint full-length track behind each bar shows how far each stat could go (255 = max).
    track = base.mark_bar(cornerRadius=4, height=12, color="#eef2f7").encode(x=alt.X("max:Q", scale=alt.Scale(domain=[0, 255]), axis=None))
    bars = base.mark_bar(cornerRadiusEnd=4, height=12, color=BLUE).encode(tooltip=["stat:N", "value:Q"])
    text = base.mark_text(align="left", dx=6, fontSize=12, fontWeight=600, color=INK).encode(text="value:Q")
    return alt.layer(track, bars, text).properties(height=168)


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
    width = int(1040 / columns) - 46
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


def pokemon_page() -> None:
    st.markdown(CSS, unsafe_allow_html=True)
    masthead("How competitive Pokémon sets change over time, from Smogon's monthly usage stats (Pokémon Showdown ladder).")
    url = st.query_params

    # Filters live in one row above the charts so the chart's context is always in view.
    with st.container(border=True):
        c1, c2, c3 = st.columns([2, 1.2, 2.4])
        fmt, cutoff = pick_format_and_cutoff(c1, c2)
        mons = pokemon_options(fmt, cutoff)
        with c3:
            default_mon = "dragonite" if "dragonite" in set(mons["smogon_pokemon"]) else mons["smogon_pokemon"].iloc[0]
            mon = st.selectbox(
                "Pokémon",
                mons["smogon_pokemon"],
                index=index_of(mons["smogon_pokemon"], url.get("pokemon"), index_of(mons["smogon_pokemon"], default_mon, 0)),
                format_func=dict(zip(mons["smogon_pokemon"], mons["label"])).get,
                help="Sorted by peak usage in this format. Type to search.",
            )
        months = months_for(fmt, cutoff)
        c5, c6 = st.columns([3.4, 1])
        with c5:
            if len(months) > 1:
                start, end = st.select_slider(
                    "Months", options=months, value=(months[0], months[-1]), format_func=lambda m: m.strftime("%b %Y")
                )
            else:
                start = end = months[0]
        with c6:
            top_n = st.slider(
                "Top N",
                1,
                len(PALETTE),
                int(url["top"]) if url.get("top", "").isdigit() and 1 <= int(url["top"]) <= len(PALETTE) else len(PALETTE),
                help=(
                    "Shows the N with the highest peak share in the range, so something big for only a few months "
                    "still shows up. Checks and counters: the N with the best average score over the range."
                ),
            )
    mon_label = mons.loc[mons["smogon_pokemon"] == mon, "label"].iloc[0]

    # --- Header: who it is and how much it's used ---
    all_cutoffs = usage_by_cutoff(fmt, mon)
    usage = all_cutoffs[all_cutoffs["cutoff"] == cutoff]
    usage_in_range = usage[(usage["month"] >= start) & (usage["month"] <= end)]
    if usage_in_range.empty:
        st.info(f"{mon_label} has no {format_label(fmt)} data between {start:%b %Y} and {end:%b %Y}.")
        return
    latest = usage_in_range.iloc[-1]
    before = usage[usage["month"] == latest["month"] - pd.DateOffset(months=1)]
    peak = usage_in_range.loc[usage_in_range["usage_rate"].idxmax()]
    info = pokemon_info(mon)

    with st.container(border=True):
        art, who, stats = st.columns([1, 2.3, 1.7], vertical_alignment="center", gap="medium")
        with art:
            if info.get("artwork_url"):
                st.image(info["artwork_url"], width=170)
        with who:
            st.markdown(
                f'<div class="dm-eyebrow">{format_label(fmt)} · rating cutoff {cutoff}</div>'
                f'<div class="dm-name">{mon_label}</div>{type_badges([info.get("type_1"), info.get("type_2")])}',
                unsafe_allow_html=True,
            )
            m1, m2, m3 = st.columns(3)
            change = latest["usage_rate"] - before["usage_rate"].iloc[0] if not before.empty else None
            m1.metric(
                f"Usage, {latest['month']:%b %Y}", f"{latest['usage_rate']:.1%}",
                delta=pp(change) if change is not None else None,
                delta_color="off" if change is not None and abs(change) < 0.0005 else "normal",
                delta_arrow="off" if change is not None and abs(change) < 0.0005 else "auto",
                chart_data=usage_in_range["usage_rate"].tolist(), chart_type="area",
                help="Share of all teams with this Pokémon. The change is from the month before.",
            )
            m2.metric(
                "Usage rank", f"#{int(latest['usage_rank'])}",
                delta=f"{int(before['usage_rank'].iloc[0] - latest['usage_rank']):+d}" if not before.empty else None,
                help="Places gained (+) or lost (−) since the month before.",
            )
            m3.metric(f"Peak, {peak['month']:%b %Y}", f"{peak['usage_rate']:.1%}", help="Highest usage in the selected months.")
        with stats:
            if info:
                st.markdown(f'<div class="dm-eyebrow">Base stats · total {int(info["base_stat_total"])}</div>', unsafe_allow_html=True)
                st.altair_chart(base_stats_chart(info), width="stretch")

    if usage_in_range["usage_rate"].median() < LOW_USAGE:
        st.warning(
            f"{mon_label} is rare in {format_label(fmt)} (usually under {LOW_USAGE:.0%} of teams), "
            "so the shares below come from few teams and jump around. Try a lower cutoff or "
            "another format."
        )

    # --- What it runs ---
    st.subheader(f"What {mon_label} runs")
    category = st.segmented_control(
        "Show", list(CATEGORIES), default=list(CATEGORIES)[index_of(SHOW_SLUGS.values(), url.get("show"), 0)],
        required=True, label_visibility="collapsed",
    )
    st.query_params.update(format=fmt, cutoff=str(cutoff), pokemon=mon, show=SHOW_SLUGS[category], top=str(top_n))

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
        if first_month > usage_in_range["month"].min():
            st.caption(f"No {category.lower()} data for {mon_label} before {first_month:%b %Y}.")

        over_time, snapshot, table_tab = st.tabs(["Over time", "First vs last month", "Table"])
        with over_time:
            view = st.segmented_control(
                "View", ["Separate", "Combined"], default="Combined" if url.get("view") == "combined" else "Separate",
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

    # --- Usage over time, at this cutoff or all of them ---
    st.subheader(f"{mon_label} usage over time")
    by_cutoff = st.segmented_control(
        "Usage view", ["This cutoff", "All cutoffs"], default="This cutoff", required=True, label_visibility="collapsed",
        help="All cutoffs: do strong players use it more or less than everyone else?",
    )
    st.caption("Share of all teams with this Pokémon. Big jumps usually mean a tier or ban change, not a trend.")
    if by_cutoff == "This cutoff":
        chart = (
            alt.Chart(usage_in_range)
            .encode(
                x=X_MONTH,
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

def overview_page() -> None:
    st.markdown(CSS, unsafe_allow_html=True)
    masthead("A format at a glance: what's used most, and who's rising or falling.")
    url = st.query_params

    with st.container(border=True):
        c1, c2, c3 = st.columns([2, 1.2, 1.4])
        fmt, cutoff = pick_format_and_cutoff(c1, c2)
        months = months_for(fmt, cutoff)
        wanted = pd.Timestamp(url["month"]) if re.fullmatch(r"\d{4}-\d{2}", url.get("month", "")) else None
        with c3:
            month = st.selectbox(
                "Month", months[::-1], index=index_of(months[::-1], wanted, 0), format_func=lambda m: m.strftime("%B %Y")
            )
    st.query_params.from_dict({"format": fmt, "cutoff": str(cutoff), "month": f"{month:%Y-%m}"})

    now = format_month(fmt, cutoff, month)
    prev_month = month - pd.DateOffset(months=1)
    has_prev = prev_month in set(months)
    prev = format_month(fmt, cutoff, prev_month) if has_prev else now.iloc[0:0]

    # Change in usage from last month, including Pokémon that weren't used in one of the two
    # months (0 there), among those on at least 1% of teams in either month.
    moves = (
        now[["smogon_pokemon", "display_name", "sprite_url", "usage_rate"]]
        .merge(prev[["smogon_pokemon", "display_name", "sprite_url", "usage_rate"]], on="smogon_pokemon",
               how="outer", suffixes=("", "_prev"))
    )
    for col in ("display_name", "sprite_url"):
        moves[col] = moves[col].fillna(moves[f"{col}_prev"])
    moves[["usage_rate", "usage_rate_prev"]] = moves[["usage_rate", "usage_rate_prev"]].fillna(0)
    moves["change"] = moves["usage_rate"] - moves["usage_rate_prev"]
    moves = moves[moves[["usage_rate", "usage_rate_prev"]].max(axis=1) >= LOW_USAGE]

    # --- Headline numbers ---
    battles = int(now["num_battles"].iloc[0])
    k1, k2, k3, k4 = st.columns(4)
    k1.metric(
        "Battles", f"{battles:,}", border=True,
        delta=f"{battles / prev['num_battles'].iloc[0] - 1:+.0%}" if has_prev and not prev.empty else None,
        help="Games played in the format this month (all ratings). The change is from the month before.",
    )
    k2.metric(
        "Pokémon used", f"{len(now):,}", border=True,
        delta=f"{len(now) - len(prev):+d}" if has_prev and not prev.empty else None, delta_color="off",
        help="Pokémon on any team, weighted by this rating cutoff.",
    )
    top = now.iloc[0]
    k3.metric(f"Most used: {top['display_name']}", f"{top['usage_rate']:.1%}", border=True, help="Share of all teams.")
    if has_prev and not moves.empty:
        riser = moves.loc[moves["change"].idxmax()]
        k4.metric(f"Biggest riser: {riser['display_name']}", f"{riser['usage_rate']:.1%}", delta=pp(riser["change"]), border=True)

    # --- Top 20 and movers ---
    left, right = st.columns([1.15, 1], gap="large")
    with left:
        st.subheader(f"Top 20, {month:%B %Y}")
        st.caption("Share of all teams with each Pokémon. A team has six, so shares add up to 600%.")
        top20 = now.head(20).copy()
        top20["name"] = [f"{r}. {n}" for r, n in zip(top20["usage_rank"], top20["display_name"])]
        rank_change = top20["prev_month_usage_rank"] - top20["usage_rank"]
        top20["text"] = [
            f"{u:.1%}" + ("" if pd.isna(d) or d == 0 else f"   {'▲' if d > 0 else '▼'}{abs(int(d))}") + ("   new" if pd.isna(d) and has_prev else "")
            for u, d in zip(top20["usage_rate"], rank_change)
        ]
        st.altair_chart(
            sprite_bars(
                top20, "name", "usage_rate", top20["name"].tolist(), alt.value(BLUE), "text", image="sprite_url",
                domain=[0, float(top20["usage_rate"].max()) * 1.25],
                tooltip=[alt.Tooltip("display_name:N", title="Pokémon"), alt.Tooltip("usage_rate:Q", title="Usage", format=".1%"),
                         alt.Tooltip("usage_rank:Q", title="Rank"), alt.Tooltip("prev_month_usage_rank:Q", title="Rank last month")],
            ),
            width="stretch",
        )
        st.caption("▲▼ places gained or lost since the month before.")
    with right:
        st.subheader("Risers and fallers")
        if not has_prev:
            st.info("No data for the month before, so nothing to compare with.")
        else:
            st.caption(f"Change in usage since {prev_month:%B %Y}, in percentage points (pp). Pokémon on at least 1% of teams in either month.")
            ups = moves[moves["change"] > 0].nlargest(8, "change")
            downs = moves[moves["change"] < 0].nsmallest(8, "change")
            movers = pd.concat([ups, downs.iloc[::-1]])
            movers["direction"] = ["Rising" if c > 0 else "Falling" for c in movers["change"]]
            movers["text"] = [f"{pp(c)}  ({p:.0%} → {u:.0%})" for c, p, u in zip(movers["change"], movers["usage_rate_prev"], movers["usage_rate"])]
            span = float(movers["change"].abs().max())
            y = alt.Y("display_name:N", sort=movers["display_name"].tolist(), title=None,
                      axis=alt.Axis(ticks=False, domain=False, labelFontSize=13, labelPadding=38, labelLimit=180, minExtent=230))
            base = alt.Chart(movers).encode(y=y)
            x = alt.X("change:Q", title=None, scale=alt.Scale(domain=[-span, span]), axis=None)
            color = alt.Color("direction:N", scale=alt.Scale(domain=["Rising", "Falling"], range=[RISE, FALL]),
                              legend=alt.Legend(orient="top", title=None))
            bars = base.mark_bar(cornerRadiusEnd=4, height=18).encode(
                x=x, color=color,
                tooltip=[alt.Tooltip("display_name:N", title="Pokémon"),
                         alt.Tooltip("usage_rate_prev:Q", title=f"{prev_month:%b %Y}", format=".1%"),
                         alt.Tooltip("usage_rate:Q", title=f"{month:%b %Y}", format=".1%")],
            )
            zero = alt.Chart(pd.DataFrame({"x": [0]})).mark_rule(color="#8a93a3").encode(x=alt.X("x:Q", scale=alt.Scale(domain=[-span, span]), axis=None))
            icons = base.mark_image(width=30, height=30).encode(url="sprite_url:N", x=alt.value(-18))
            height = 30 * len(movers)
            # The numbers get their own column right of the bars, so they never run into
            # the bars, the sprites or the edge, however long or short each bar is.
            numbers = alt.Chart(movers).mark_text(fontSize=12, color=MUTED, align="left").encode(
                y=alt.Y("display_name:N", sort=movers["display_name"].tolist(), axis=None), text="text:N", x=alt.value(0),
            ).properties(width=150, height=height)
            st.altair_chart(
                alt.hconcat((zero + bars + icons).properties(width=150, height=height), numbers, spacing=12),
                width="content",
            )

    # --- The top 15 over the past year ---
    st.subheader("The top 15 over the past year")
    st.caption(f"Usage of {month:%B %Y}'s top 15, month by month. Blank: not used that month.")
    year = [m for m in months if month - pd.DateOffset(months=11) <= m <= month]
    hist = format_history(fmt, cutoff, year[0], month, tuple(now.head(15)["smogon_pokemon"]))
    names = now.head(15)["display_name"].tolist()
    heat = alt.Chart(hist).encode(
        x=alt.X("month:O", title=None, timeUnit="yearmonth", axis=alt.Axis(format="%b %y", labelAngle=0, ticks=False, domain=False)),
        y=alt.Y("display_name:N", sort=names, title=None, axis=alt.Axis(ticks=False, domain=False, labelFontSize=13, labelLimit=200)),
    )
    cells = heat.mark_rect(cornerRadius=4, stroke="white", strokeWidth=2).encode(
        color=alt.Color("usage_rate:Q", title="Usage", scale=alt.Scale(range=SEQUENTIAL, domainMin=0),
                        legend=alt.Legend(format="%", orient="right", gradientLength=200)),
        tooltip=[alt.Tooltip("display_name:N", title="Pokémon"), alt.Tooltip("month:T", title="Month", format="%b %Y"),
                 alt.Tooltip("usage_rate:Q", title="Usage", format=".1%"), alt.Tooltip("usage_rank:Q", title="Rank")],
    )
    st.altair_chart(cells.properties(height=30 * len(names)), width="stretch")

    # --- Everything, as a table; a click opens that Pokémon ---
    st.subheader("Every Pokémon")
    st.caption("Click a row to open that Pokémon's page.")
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


# --- App ------------------------------------------------------------------------------

st.set_page_config(page_title="Dowsing Machine", page_icon=":material/insights:", layout="wide")

if not DB_PATH.startswith("md:") and not os.path.exists(DB_PATH):
    st.error(f"Database not found at `{DB_PATH}`. Run the loaders and `dbt build` first.")
    st.stop()

# The Pokémon page stays the default (at the root URL), so existing shared links still work.
POKEMON_PAGE = st.Page(pokemon_page, title="Pokémon", icon=":material/search:", default=True)
OVERVIEW_PAGE = st.Page(overview_page, title="Format overview", icon=":material/leaderboard:", url_path="format")
st.navigation([POKEMON_PAGE, OVERVIEW_PAGE], position="top").run()
